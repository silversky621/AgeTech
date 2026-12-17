"""AI readings of unclear welfare age conditions: checks, the nightly job, admin
review and their use in recommendations (only after approval)."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from agetech_data.textutil import sha256_json
from sqlalchemy import func, select
from test_admin_guides import admin_db as shared_admin_db
from test_welfare_import import node, snapshot

from app.core.auth import AuthContext, current_auth
from app.core.database import get_db
from app.jobs import read_welfare_ages as job
from app.jobs.import_welfare import apply_import, prepare_import
from app.models import WelfareAgeReading, WelfareRevision
from app.services.welfare_age_reading import (
    AgeReading,
    content_key,
    decide,
    verify,
)
from app.services.welfare_catalog import age_changes, recommend_services

admin_db = shared_admin_db

BASE = "/api/v1/admin/welfare-ages"
LOAN = ("미소금융", "자영업자, 금융취약계층, 청년(만 19세~34세)")
LONGEVITY = (
    "장수수당",
    "1) 지원대상 - 만 85세 이상 어르신 2) 선정기준 - 1년 이상 거주",
)
SENIOR = ("교통 지원", "만 65세 이상")
NOW = datetime(2026, 12, 16, 3, 30, tzinfo=UTC)
SETTINGS = SimpleNamespace(gemini_model="gemini-test")


def group(evidence, low=None, high=None, other=None):
    return {
        "evidence": evidence,
        "applicant_min_age": low,
        "applicant_max_age": high,
        "other_person_age": other,
        "other_conditions": None,
    }


LOAN_GROUPS = [
    group(["자영업자"]),
    group(["금융취약계층"]),
    group(["청년(만 19세~34세)"], 19, 34),
]
LONGEVITY_GROUPS = [group(["만 85세 이상 어르신"], 85)]


def test_verify_rejects_evidence_and_ages_not_in_the_text():
    title, target = LOAN
    assert verify(title, target, AgeReading(groups=LOAN_GROUPS)) == []
    # Spacing differences and a trailing ellipsis are not changes of wording.
    spaced = [group(["청년(만 19세 ~ 34세)…"], 19, 34)]
    assert verify(title, target, AgeReading(groups=spaced)) == []
    wrong = [
        group(["청년(만 19세~39세)"], 19, 39),
        group(["자영업자"], 65),
        group(["청년(만 19세~34세)"], 34, 19),
    ]
    assert verify(title, target, AgeReading(groups=wrong)) == [
        "근거가 원문에 없음",
        "나이 숫자가 근거에 없음",
        "범위가 뒤집힘",
    ]
    # '35세 미만' is stored as 34.
    under = [group(["35세 미만"], None, 34)]
    assert verify("청년", "35세 미만", AgeReading(groups=under)) == []


def test_decide_hides_only_when_no_group_takes_the_age():
    title, target = LOAN
    young = decide(LOAN_GROUPS, 30, title, target)
    assert (young.hide, young.fits, young.score) == (False, True, 1)
    assert "원문에 ‘만 19세~34세’ 안내가 있어요" in young.note
    older = decide(LOAN_GROUPS, 70, title, target)
    assert (older.hide, older.fits, older.score) == (False, None, 0)
    assert "나이 조건이 없는 대상(‘자영업자’)도" in older.note
    care = [group(["1) 85세 이상 노인을 부양하는 세대"], other="노인 85세 이상")]
    family = decide(care, 70, "봉양수당", "85세 이상 노인을 부양하는 세대")
    assert (family.hide, family.fits) == (False, None)
    assert "가족 나이 조건(‘85세 이상’)" in family.note
    # Long pieces lose their list marker and are cut to 40 characters.
    piece = (
        "- 수급자 또는 차상위계층 중 장기간 입원을 요하여 간병이 필요한 홀로 사는 노인"
    )
    note = decide([group([piece])], 70, "간병비", piece).note
    assert "(‘수급자 또는 차상위계층" in note and "…’)도 있어요" in note
    title, target = LONGEVITY
    assert decide(LONGEVITY_GROUPS, 70, title, target).hide is True
    assert decide(LONGEVITY_GROUPS, 90, title, target).fits is True
    # A family allowance keeps the rule-based note even if the reading is wrong.
    assert decide(LONGEVITY_GROUPS, 70, "효행장려금", target) is None
    assert age_changes(*LONGEVITY, LONGEVITY_GROUPS, [False])[0] == set(range(65, 85))
    assert not age_changes(*LOAN, LOAN_GROUPS, [False])[0]


VACCINE = ("예방접종 지원", "60세 이상 어르신(1966. 12. 31. 이전 출생자, 2026년 기준)")
MISSING_AGE = [group(["60세 이상 어르신"])]


@pytest.mark.parametrize(
    ("text", "groups"),
    [
        (VACCINE, MISSING_AGE),
        (LONGEVITY, LONGEVITY_GROUPS),
        (LOAN, LOAN_GROUPS),
        (("효행수당", LONGEVITY[1]), LONGEVITY_GROUPS),
        (("청년 지원", "1) 0~18세 2) 105세 이상"), [group(["0~18세"], 0, 18)]),
        (("경로우대업소 지원", LONGEVITY[1]), LONGEVITY_GROUPS),
    ],
)
def test_preview_matches_recommendations_at_every_age(text, groups):
    title, target = text
    candidate = SimpleNamespace(name=title, target_text=target, serv_id="WLF1")

    def visible(age, reading):
        candidate.age_groups = reading
        return bool(recommend_services([(candidate, "", "national")], age, True))

    for flags in ([False], [True], [True, False]):
        removed, added = set(), set()
        for tagged in flags:
            candidate.life_stages = ["중장년"] if tagged else []
            for age in range(121):
                before, after = visible(age, None), visible(age, groups)
                if before and not after:
                    removed.add(age)
                if after and not before:
                    added.add(age)
        assert age_changes(title, target, groups, flags)[:2] == (removed, added)


def test_preview_distinguishes_candidate_and_score_changes():
    loss = set(range(60, 65))
    assert age_changes(*VACCINE, MISSING_AGE, [False]) == (loss, set(), set())
    # A middle-age tag keeps 40–59 visible, but the unmatched cue (-1)
    # becomes an unbounded group (0). Another service can lose ages 60–64.
    changed = set(range(40, 60))
    assert age_changes(*VACCINE, MISSING_AGE, [True]) == (set(), set(), changed)
    assert age_changes(*VACCINE, MISSING_AGE, [True, False]) == (loss, set(), changed)
    assert age_changes(*LONGEVITY, LONGEVITY_GROUPS, [True]) == (
        set(range(40, 85)),
        set(),
        set(range(85, 121)),
    )
    lower = [group(["60세 이상 어르신"], 50)]
    assert age_changes(*VACCINE, lower, [False])[1] == set(range(50, 60))


def catalog(tmp_path, texts):
    ids = tuple(f"WLF{index}" for index in range(len(texts)))
    path = snapshot(tmp_path, ids=ids)
    payload = json.loads(path.read_text(encoding="utf-8"))
    for item, (title, target) in zip(payload["items"], texts, strict=True):
        item["list"]["servNm"] = item["detail"]["servNm"] = title
        item["detail"]["tgtrDtlCn"] = target
        item["detail_xml"] = node("wantedDtl", item["detail"])
    payload["meta"]["items_sha256"] = sha256_json(payload["items"])
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def readings(admin_db, tmp_path):
    env = admin_db
    # The same longevity text is published twice: one reading serves both.
    texts = [LOAN, LONGEVITY, LONGEVITY, SENIOR]
    apply_import(env.db, prepare_import(catalog(tmp_path, texts), source="central"))
    env.db.commit()
    return env


class Reader:
    def __init__(self, answers=None, busy=0):
        self.answers = answers or {}
        # The first `busy` calls get Gemini's 503 "high demand".
        self.busy = busy
        self.calls = []

    def __call__(self, settings, title, target):
        self.calls.append(title)
        if self.busy:
            self.busy -= 1
            raise job.ReadFailed("unavailable")
        answer = self.answers.get(title, {LOAN[0]: LOAN_GROUPS}.get(title))
        if isinstance(answer, Exception):
            raise answer
        groups = answer if answer is not None else LONGEVITY_GROUPS
        return settings.gemini_model, AgeReading(groups=groups)


def run(db, reader, limit=250, now=NOW, sleeps=None):
    return job.run(
        db,
        SETTINGS,
        limit,
        reader=reader,
        sleep=(sleeps.append if sleeps is not None else lambda seconds: None),
        clock=lambda: now,
    )


def stored(db):
    db.expire_all()
    return {row.title: row for row in db.scalars(select(WelfareAgeReading))}


def test_content_key_matches_python_sha256(readings):
    db = readings.db
    rows = db.execute(
        select(
            WelfareRevision.title,
            WelfareRevision.target_text,
            content_key(WelfareRevision.title, WelfareRevision.target_text),
        )
    ).all()
    assert len(rows) == 4
    for title, target, digest in rows:
        text = f"{title}\n{target}".encode()
        assert digest == hashlib.sha256(text).hexdigest()


def test_job_reads_each_unclear_text_once_within_the_daily_cap(readings):
    db = readings.db
    reader = Reader()
    sleeps = []
    summary = run(db, reader, limit=1, sleeps=sleeps)
    assert summary | {"reader_version": None} == {
        "status": "ok",
        "reader_version": None,
        "needs_reading": 2,
        "due": 2,
        "read_since_quota_reset": 0,
        "limit": 1,
        "read": 1,
        "failed": 0,
        "skipped": 0,
    }
    # Clear texts (교통 지원) are never sent; new texts go in title order.
    assert reader.calls == ["미소금융"] and sleeps == []
    # NOW is 19:30 Pacific time: the cap holds until Gemini's limits reset at
    # midnight there, however late the scheduled run started.
    same_day = NOW + timedelta(hours=4, minutes=29)
    assert run(db, reader, limit=1, now=same_day)["status"] == "daily_limit"
    assert reader.calls == ["미소금융"]
    next_day = NOW + timedelta(hours=4, minutes=31)
    later = run(db, reader, limit=1, now=next_day, sleeps=sleeps)
    assert later["read"] == 1 and reader.calls == ["미소금융", "장수수당"]
    rows = stored(db)
    assert set(rows) == {"미소금융", "장수수당"}
    loan = rows["미소금융"]
    assert (loan.groups, loan.problems, loan.error) == (LOAN_GROUPS, [], None)
    assert (loan.model, loan.attempts, loan.version, loan.review_status) == (
        "gemini-test",
        1,
        1,
        "pending",
    )
    # Nothing is read again once every text has a reading.
    assert run(db, reader, now=NOW + timedelta(days=3))["due"] == 0


def test_job_waits_once_on_a_rate_limit_then_stops_without_storing(readings):
    db = readings.db
    reader = Reader({LOAN[0]: job.RateLimited()})
    sleeps = []
    summary = run(db, reader, sleeps=sleeps)
    assert summary["status"] == "rate_limited" and summary["read"] == 0
    assert reader.calls == ["미소금융", "미소금융"]
    assert sleeps and sleeps[0] >= job.RATE_LIMIT_WAIT_SECONDS
    assert stored(db) == {}
    refused = run(db, Reader({LOAN[0]: job.Refused("http_403")}))
    assert refused["status"] == "http_403" and stored(db) == {}


def test_overloaded_model_is_called_again_after_short_waits(readings, monkeypatch):
    db = readings.db
    sleeps = []
    reader = Reader(busy=2)
    summary = run(db, reader, sleeps=sleeps)
    assert (summary["status"], summary["read"], summary["failed"]) == ("ok", 2, 0)
    assert reader.calls == ["미소금융", "미소금융", "미소금융", "장수수당"]
    assert sleeps[:2] == list(job.UNAVAILABLE_WAITS)
    assert stored(db)["미소금융"].attempts == 1
    # Still overloaded after the waits: the text fails and waits for a later night,
    # and texts failing like this in a row stop the run.
    monkeypatch.setattr(job, "READER_VERSION", "welfare-age-ai-next")
    monkeypatch.setattr(job, "MAX_UNAVAILABLE_IN_A_ROW", 1)
    reader = Reader(busy=99)
    summary = run(db, reader, now=NOW + timedelta(days=1))
    assert (summary["status"], summary["read"], summary["failed"]) == (
        "unavailable",
        0,
        1,
    )
    # Both texts are outdated; whichever comes first is called three times.
    assert len(reader.calls) == 3 and len(set(reader.calls)) == 1
    assert stored(db)[reader.calls[0]].error == "unavailable"


def test_failed_readings_are_retried_on_later_nights_at_most_three_times(readings):
    db = readings.db
    reader = Reader({LOAN[0]: job.ReadFailed("invalid")})
    assert run(db, reader)["failed"] == 1
    row = stored(db)["미소금융"]
    assert (row.groups, row.error, row.attempts) == (None, "invalid", 1)
    # Not again the same night, even in a retry run.
    assert run(db, reader, now=NOW + timedelta(hours=2))["due"] == 0
    for day in (1, 2, 3):
        run(db, reader, now=NOW + timedelta(days=day))
    assert stored(db)["미소금융"].attempts == job.MAX_ATTEMPTS
    assert reader.calls.count("미소금융") == job.MAX_ATTEMPTS


def test_outdated_readings_are_read_again_unless_reviewed(readings, monkeypatch):
    db = readings.db
    run(db, Reader())
    rows = stored(db)
    rows["장수수당"].review_status = "approved"
    db.commit()
    monkeypatch.setattr(job, "READER_VERSION", "welfare-age-ai-next")
    reader = Reader()
    run(db, reader, now=NOW + timedelta(days=1))
    assert reader.calls == ["미소금융"]
    rows = stored(db)
    assert rows["미소금융"].reader_version == "welfare-age-ai-next"
    assert rows["미소금융"].version == 2
    assert rows["장수수당"].version == 1


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "", None),
        ("POST", f"/{uuid4()}/review", {"expected_version": 1, "status": "approved"}),
    ],
)
def test_age_review_routes_require_admin(client, method, path, body):
    db = Mock()
    client.app.dependency_overrides[get_db] = lambda: db
    assert client.request(method, BASE + path, json=body).status_code == 401
    client.app.dependency_overrides[current_auth] = lambda: AuthContext(
        user=SimpleNamespace(id=uuid4(), role="user"), session=SimpleNamespace()
    )
    assert client.request(method, BASE + path, json=body).status_code == 403
    db.scalar.assert_not_called()
    db.commit.assert_not_called()


def listing(env, **params):
    response = env.client.get(BASE, params=params, headers=env.headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def decide_on(env, row, status):
    return env.client.post(
        f"{BASE}/{row['id']}/review",
        headers=env.headers,
        json={"expected_version": row["version"], "status": status},
    )


def recommended(env, age):
    response = env.client.post(
        "/api/v1/welfare/recommendations", json={"age": age, "region": "대구"}
    )
    assert response.status_code == 200, response.text
    return {
        item["item"]["title"]: item["reasons"]
        for item in response.json()["data"]["items"]
    }


def test_only_approved_readings_change_recommendations(readings):
    env = readings
    run(env.db, Reader({LOAN[0]: [group(["자영업자"], 65)]}))
    before = recommended(env, 70)
    assert "장수수당" in before
    page = listing(env)
    assert page["total"] == 1
    [longevity] = page["items"]
    assert longevity["title"] == "장수수당" and longevity["services"] == 2
    assert longevity["hidden_ages"] == [{"start": 65, "end": 84}]
    assert longevity["added_ages"] == []
    assert longevity["score_changed_ages"] == [{"start": 85, "end": 120}]
    # The loan reading cites an age that is not in its evidence.
    [loan] = listing(env, state="unusable")["items"]
    assert loan["problems"] == ["나이 숫자가 근거에 없음"]
    assert decide_on(env, loan, "approved").status_code == 409

    approved = decide_on(env, longevity, "approved")
    assert approved.status_code == 200, approved.text
    approved = approved.json()["data"]
    assert (approved["review_status"], approved["version"]) == ("approved", 2)
    assert approved["reviewed_at"] is not None
    stale = decide_on(env, longevity, "rejected")
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "WELFARE_AGE_CHANGED"
    assert listing(env)["total"] == 0
    assert listing(env, state="approved", hides_only=True)["total"] == 1

    assert "장수수당" not in recommended(env, 70)
    reasons = recommended(env, 90)["장수수당"]
    assert any("원문에 ‘만 85세 이상’ 안내가 있어요" in reason for reason in reasons)
    assert recommended(env, 70).keys() == before.keys() - {"장수수당"}

    undone = decide_on(env, approved, "pending").json()["data"]
    assert (undone["review_status"], undone["reviewed_at"]) == ("pending", None)
    assert recommended(env, 70).keys() == before.keys()
    count = select(func.count()).select_from(WelfareAgeReading)
    assert env.db.scalar(count) == 2


def test_preview_catches_lost_age_evidence_before_approval(admin_db, tmp_path):
    db = admin_db.db
    path = catalog(tmp_path, [VACCINE])
    apply_import(db, prepare_import(path, source="central"))
    db.commit()
    run(db, Reader({VACCINE[0]: MISSING_AGE}))
    [row] = listing(admin_db, hides_only=True)["items"]
    assert row["hidden_ages"] == [{"start": 60, "end": 64}]
    assert VACCINE[0] in recommended(admin_db, 60)
    saved = decide_on(admin_db, row, "approved").json()["data"]
    assert saved["hidden_ages"] == row["hidden_ages"]
    assert VACCINE[0] not in recommended(admin_db, 60)
    assert VACCINE[0] in recommended(admin_db, 65)
