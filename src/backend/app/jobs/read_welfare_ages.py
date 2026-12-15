"""Read unclear welfare age conditions with Gemini, under a daily cap.

    uv run python -m app.jobs.read_welfare_ages                # count only, no AI calls
    uv run python -m app.jobs.read_welfare_ages --apply --limit 250  # daily_refresh step

Only texts the rule-based reader cannot settle are read
(services.welfare_age.needs_reading), once per distinct title and target text.
Readings are stored for admin review and change recommendations only after
approval (services.welfare_age_reading).

The Gemini key is shared with the app's AI features (free tier, 2026-12: about 500
requests a day per model). This job uses only the first configured model, so the
app keeps its fallback models, and reads at most --limit texts per Gemini quota
day, which also holds when the scheduled run starts hours late. It calls an
overloaded model again after a short wait and stops at a rate limit that a
one-minute wait does not clear. A failed reading is tried again on a later night,
at most three times.
"""

import argparse
import json
import time
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import engine
from app.core.kakao import NoRedirect
from app.models import WelfareAgeReading, WelfareRevision
from app.services import gemini_ai
from app.services.welfare_age import needs_reading
from app.services.welfare_age_reading import (
    READER_VERSION,
    SYSTEM,
    AgeReading,
    content_key,
    user_message,
    verify,
)
from app.services.welfare_catalog import active_welfare

DEFAULT_LIMIT = 250
MAX_ATTEMPTS = 3
# Gemini's daily limits reset at midnight Pacific time (17:00 KST in winter).
QUOTA_ZONE = ZoneInfo("America/Los_Angeles")
# A failed or outdated reading waits for a later night, not the next retry run.
RETRY_AFTER = timedelta(hours=20)
# Free-tier flash-lite allows about 15 requests a minute.
PACE_SECONDS = 5.0
RATE_LIMIT_WAIT_SECONDS = 60.0
# Gemini answers 503 "high demand" in bursts (2026-12-15: 4 of 7 calls, and 3 of
# 4 calls succeeded minutes later), so an overloaded call is tried again twice.
UNAVAILABLE_WAITS = (15.0, 30.0)
# Gemini down: stop instead of using up the attempts of every waiting text.
MAX_UNAVAILABLE_IN_A_ROW = 3
TIMEOUT_SECONDS = 40


class RateLimited(Exception):
    pass


class Refused(Exception):
    """The request itself is refused (key, model): no reading can succeed."""


class ReadFailed(Exception):
    """This text was not read; the reason is a short code stored on the row."""


def read(settings, title: str, target: str) -> tuple[str, AgeReading]:
    model = settings.gemini_model
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": user_message(title, target)},
            ],
            "max_tokens": 3000,
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        gemini_ai.ENDPOINT,
        data=body,
        headers={
            "Authorization": "Bearer " + settings.gemini_api_key.get_secret_value(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    opener = build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(gemini_ai.MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        status = error.code
        error.close()
        if status == 429:
            raise RateLimited from None
        if status >= 500:
            raise ReadFailed("unavailable") from None
        raise Refused(f"http_{status}") from None
    except (URLError, OSError):
        raise ReadFailed("unavailable") from None
    if len(raw) > gemini_ai.MAX_RESPONSE_BYTES:
        raise ReadFailed("oversized")
    try:
        choice = json.loads(raw)["choices"][0]
        finished = choice.get("finish_reason") == "stop"
        text = choice["message"]["content"].strip()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ReadFailed("invalid") from None
    if not finished:
        raise ReadFailed("incomplete")
    try:
        data = gemini_ai._single_json(gemini_ai._after_reasoning(text))
        return model, AgeReading.model_validate(data)
    except ValueError:  # also pydantic's ValidationError
        raise ReadFailed("invalid") from None


def quota_day_start(now: datetime) -> datetime:
    """When Gemini's daily limits were last reset."""
    return now.astimezone(QUOTA_ZONE).replace(hour=0, minute=0, second=0, microsecond=0)


def plan(db, now: datetime):
    """Texts that need a reading, those due now, and texts tried this quota day."""
    key = content_key(WelfareRevision.title, WelfareRevision.target_text)
    statement = active_welfare().with_only_columns(
        WelfareRevision.title,
        WelfareRevision.target_text,
        key,
        maintain_column_froms=True,
    )
    texts = {}
    for title, target, digest in db.execute(statement):
        if digest not in texts and needs_reading(target, title):
            texts[digest] = (title, target)
    rows = {row.content_sha256: row for row in db.scalars(select(WelfareAgeReading))}
    new, retry, outdated = [], [], []
    for digest, (title, target) in texts.items():
        row = rows.get(digest)
        if row is None:
            new.append((digest, title, target))
        elif row.review_status != "pending" or row.last_attempt_at > now - RETRY_AFTER:
            continue
        elif row.error is not None:
            if row.attempts < MAX_ATTEMPTS:
                retry.append((digest, title, target))
        elif row.reader_version != READER_VERSION:
            outdated.append((digest, title, target))
    used = db.scalar(
        select(func.count())
        .select_from(WelfareAgeReading)
        .where(WelfareAgeReading.last_attempt_at >= quota_day_start(now))
    )
    due = [*sorted(new, key=lambda item: item[1:]), *retry, *outdated]
    return texts, due, used


def save(db, digest, title, target, *, model, reading, error, now) -> bool:
    """Store one result; False when an admin reviewed the text meanwhile."""
    row = db.scalar(
        select(WelfareAgeReading)
        .where(WelfareAgeReading.content_sha256 == digest)
        .with_for_update()
    )
    if row is None:
        row = WelfareAgeReading(
            content_sha256=digest, attempts=0, version=0, review_status="pending"
        )
        db.add(row)
    elif row.review_status != "pending":
        db.rollback()
        return False
    row.title, row.target_text = title, target
    row.reader_version = READER_VERSION
    row.model = model
    row.groups = [group.model_dump() for group in reading.groups] if reading else None
    row.problems = verify(title, target, reading) if reading else []
    row.error = error
    row.attempts += 1
    row.last_attempt_at = now
    row.version += 1
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    return True


def run(db, settings, limit, *, reader=read, sleep=time.sleep, clock=None):
    clock = clock or (lambda: datetime.now(UTC))
    texts, due, used = plan(db, clock())
    db.rollback()
    budget = max(0, limit - used)
    summary = {
        "status": "ok",
        "reader_version": READER_VERSION,
        "needs_reading": len(texts),
        "due": len(due),
        "read_since_quota_reset": used,
        "limit": limit,
        "read": 0,
        "failed": 0,
        # Reviewed by an admin meanwhile, or stored by another run.
        "skipped": 0,
    }
    if due and not budget:
        summary["status"] = "daily_limit"
    last_call = None

    def call(title, target):
        nonlocal last_call
        wait, rate_limits, overloads = 0.0, 0, 0
        while True:
            if last_call is not None:
                sleep(max(wait, PACE_SECONDS - (time.monotonic() - last_call)))
            last_call = time.monotonic()
            try:
                return reader(settings, title, target)
            except RateLimited:
                if rate_limits:
                    raise
                rate_limits, wait = 1, RATE_LIMIT_WAIT_SECONDS
            except ReadFailed as failure:
                retries_left = overloads < len(UNAVAILABLE_WAITS)
                if str(failure) != "unavailable" or not retries_left:
                    raise
                wait = UNAVAILABLE_WAITS[overloads]
                overloads += 1

    unavailable = 0
    for digest, title, target in due[:budget]:
        try:
            model, reading = call(title, target)
            error = None
        except RateLimited:
            summary["status"] = "rate_limited"
            break
        except Refused as refused:
            summary["status"] = str(refused)
            break
        except ReadFailed as failure:
            model, reading, error = settings.gemini_model, None, str(failure)
        stored = save(
            db,
            digest,
            title,
            target,
            model=model,
            reading=reading,
            error=error,
            now=clock(),
        )
        summary[("failed" if error else "read") if stored else "skipped"] += 1
        unavailable = unavailable + 1 if error == "unavailable" else 0
        if unavailable >= MAX_UNAVAILABLE_IN_A_ROW:
            summary["status"] = "unavailable"
            break
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="call Gemini and store")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    args = parser.parse_args(argv)
    if not 0 < args.limit <= 400:
        parser.error("--limit must be between 1 and 400")
    settings = get_settings()
    with Session(engine) as db:
        if not args.apply:
            texts, due, used = plan(db, datetime.now(UTC))
            summary = {
                "status": "dry_run",
                "needs_reading": len(texts),
                "due": len(due),
                "read_since_quota_reset": used,
            }
        elif not settings.gemini_ai_enabled or settings.gemini_api_key is None:
            summary = {"status": "disabled"}
        else:
            summary = run(db, settings, args.limit)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
