"""Serve published welfare revisions using the data pipeline's regional matching rules."""

import re
from datetime import date
from itertools import pairwise
from types import SimpleNamespace

from agetech_data.welfare.query import SCOPE_ORDER, services_for
from agetech_data.welfare.revision import SOURCES
from sqlalchemy import Text, and_, column, func, or_, select, true
from sqlalchemy.dialects.postgresql import JSONB

from app.models import WelfareAgeReading, WelfareRevision, WelfareService
from app.schemas.catalog import WelfareRecord
from app.services.welfare_age import age_expressions, read_age
from app.services.welfare_age_reading import content_key, decide

RULES_VERSION = "welfare-candidates-v4"
_STORE_SUPPORT = re.compile(r"경로\s*우대\s*업소.*(?:보상|지원)")
_OLDER_ADULT = 65
# Source life-stage tags carry no published age range; trust "중장년" only for
# ages it unambiguously covers.
_MIDDLE_AGE = range(40, 65)
_ALONE = re.compile(r"독거|홀로|1\s*인\s*가구|일인\s*가구")


def welfare_sources():
    return or_(
        *(
            and_(
                WelfareService.provider == source["provider"],
                WelfareService.scope == source["scope"],
            )
            for source in SOURCES.values()
        )
    )


def active_welfare():
    return (
        select(WelfareService, WelfareRevision)
        .join(
            WelfareRevision,
            (WelfareRevision.id == WelfareService.active_revision_id)
            & (WelfareRevision.service_id == WelfareService.id),
        )
        .where(
            welfare_sources(),
            WelfareService.publication_status == "published",
            WelfareRevision.quality_status != "hold",
            WelfareRevision.detail_state == "ready",
        )
    )


def welfare_record(service: WelfareService, revision: WelfareRevision) -> WelfareRecord:
    normalized = revision.normalized
    return WelfareRecord(
        service_id=service.source_id,
        scope=service.scope,
        region_scope=region_scope(service, revision),
        ctpv=normalized.get("ctpv"),
        sgg=normalized.get("sgg"),
        title=revision.title,
        summary=revision.summary,
        target_text=revision.target_text,
        selection_text=revision.selection_text,
        benefit_text=revision.benefit_text,
        application=[
            {"method": entry.get("name") or "", "description": entry.get("value") or ""}
            for entry in revision.application
        ],
        contacts=[
            {"name": entry.get("name") or "", "contact": entry.get("value") or ""}
            for entry in revision.contacts
        ],
        criteria_year=revision.criteria_year,
        application_status="unknown",
        detail_state=revision.detail_state,
        quality_status=revision.quality_status,
        issues=revision.issues,
        source={
            "provider": service.provider,
            "source_id": service.source_id,
            "source_url": revision.source_url,
            "checked_at": service.last_checked_at,
            "detail_checked_at": service.last_detail_checked_at,
            "raw_sha256": revision.raw_sha256,
            "revision_id": revision.id,
        },
    )


def region_scope(service: WelfareService, revision: WelfareRevision) -> str:
    return _region_scope(service.scope, revision.normalized["scope"])


def _region_scope(service_scope: str, normalized_scope: str | None) -> str:
    # Earlier central imports stored "central_nationwide" in normalized.scope.
    if service_scope == "central_nationwide":
        return "national"
    return normalized_scope


# jsonb_to_record reads the stored JSON once per row, while ->> decompresses it
# again for every key (41 ms against 88 ms for the whole catalog on the server).
_STORED = (
    func.jsonb_to_record(WelfareRevision.normalized)
    .table_valued(
        column("ctpv", Text),
        column("sgg", Text),
        column("scope", Text),
        column("period_end", Text),
        column("quality_flags", JSONB),
        column("life_stages", JSONB),
    )
    .render_derived(name="stored", with_types=True)
    .lateral()
)
# Groups of the admin-approved age reading of the same title and target text.
_APPROVED_AGES = (
    select(WelfareAgeReading.groups)
    .where(
        WelfareAgeReading.content_sha256
        == content_key(WelfareRevision.title, WelfareRevision.target_text),
        WelfareAgeReading.review_status == "approved",
    )
    .correlate(WelfareRevision)
    .scalar_subquery()
)
_CANDIDATE_COLUMNS = (
    WelfareRevision.id.label("revision_id"),
    WelfareService.source_id,
    WelfareService.scope,
    WelfareRevision.title,
    WelfareRevision.target_text,
    WelfareRevision.detail_state,
    _STORED.c.ctpv,
    _STORED.c.sgg,
    _STORED.c.scope.label("normalized_scope"),
    _STORED.c.period_end,
    _STORED.c.quality_flags,
    _STORED.c.life_stages,
    _APPROVED_AGES.label("age_groups"),
)


def welfare_candidates(db, statement) -> list[SimpleNamespace]:
    """The fields regional matching and ranking read, for each row of an
    active_welfare() statement.

    Loading whole revisions (with the raw and normalized source data, about 5 MB
    for the 1,471 services on the server) took about 380 ms (2026-12-15), so only
    the rows shown are loaded in full, by welfare_rows.
    """
    # Project the stored revision, rather than normalize its raw data again under
    # possibly newer rules. services_for only reads these regional/period fields.
    return [
        SimpleNamespace(
            revision_id=row.revision_id,
            serv_id=row.source_id,
            name=row.title,
            target_text=row.target_text,
            ctpv=row.ctpv,
            sgg=row.sgg,
            scope=_region_scope(row.scope, row.normalized_scope),
            period_end=row.period_end,
            quality_flags=row.quality_flags or [],
            detail_status=row.detail_state,
            life_stages=row.life_stages or [],
            age_groups=row.age_groups,
        )
        for row in db.execute(
            statement.outerjoin(_STORED, true()).with_only_columns(
                *_CANDIDATE_COLUMNS, maintain_column_froms=True
            )
        )
    ]


def welfare_rows(db, revision_ids) -> dict:
    """(service, revision) by revision id, for revisions that are still active.

    A revision replaced or held since its candidate was read is left out.
    """
    if not revision_ids:
        return {}
    return {
        revision.id: (service, revision)
        for service, revision in db.execute(
            active_welfare().where(WelfareRevision.id.in_(revision_ids))
        )
    }


def matching_services(
    candidates, region: str | None, district: str | None, as_of: date
):
    if region is not None:
        query, matches = services_for(candidates, region, district, as_of=as_of)
        return query.notes, [
            (match["record"], match["reason"], match["match"]) for match in matches
        ]
    # Without a regional filter the catalog includes all regions, but never
    # promotes a service whose recorded end date has already passed.
    today = as_of.isoformat()
    current = [
        candidate
        for candidate in candidates
        if not (
            candidate.period_end < today
            if candidate.period_end
            else "period_ended" in candidate.quality_flags
        )
    ]
    current.sort(key=lambda candidate: (candidate.name, candidate.serv_id))
    return [], [(candidate, "", candidate.scope) for candidate in current]


def _age_check(title, target, age: int, groups):
    """(fits, note, score) for the applicant's age, or None to hide the service.

    Hide only when the text clearly states the applicant's age and it does not
    match, or when an admin-approved reading of an unclear text says so; an
    unclear age condition otherwise stays visible with a note.
    """
    rule = read_age(target, title, age)
    if not rule.certain and groups is not None:
        decision = decide(groups, age, title, target)
        if decision is not None:
            if decision.hide:
                return None
            return decision.fits, decision.note, decision.score
    if rule.certain and rule.fits is False:
        return None
    if rule.certain and rule.cue:
        return (
            rule.fits,
            f"지원 대상 원문에 ‘{rule.cue}’ 안내가 있어요. 세부 조건을 확인해 주세요.",
            1,
        )
    if rule.cue:
        return (
            rule.fits,
            f"지원 대상 원문에 나이 조건(‘{rule.cue}’)이 있어요. "
            "본인에게 해당하는지 확인해 주세요.",
            0 if rule.fits else -1,
        )
    return rule.fits, None, 0


def _age_result(title, target, age: int, groups, middle_aged: bool):
    """Eligibility and ranking before the age-independent living-alone bonus."""
    if _STORE_SUPPORT.search(title):
        return None
    checked = _age_check(title, target, age, groups)
    if checked is None:
        return None
    fits, note, score = checked
    # The catalog targets older adults. Other ages need evidence or a matching tag.
    if age < _OLDER_ADULT and not (fits or (age in _MIDDLE_AGE and middle_aged)):
        return None
    return note, score


def age_changes(title: str, target: str, groups: list[dict], middle_aged: list[bool]):
    """Compare unapproved and approved candidates for each published variant.

    Region and period matching precede this step. The same text can be used
    by several services with different life-stage tags. Report the union.
    """
    hidden, added, score_changed = set(), set(), set()
    # Within each interval the rule, group bounds and life-stage tests are
    # constant. Avoid parsing every source 242 times per admin request.
    cuts = {0, _MIDDLE_AGE.start, _OLDER_ADULT, 121}
    for _, _, low, high in age_expressions(target):
        cuts.update((low, high + 1))
    for group in groups:
        if (low := group["applicant_min_age"]) is not None:
            cuts.add(low)
        if (high := group["applicant_max_age"]) is not None:
            cuts.add(high + 1)
    bounds = sorted(cuts)
    for tagged in set(middle_aged):
        for age, stop in pairwise(bounds):
            before = _age_result(title, target, age, None, tagged)
            after = _age_result(title, target, age, groups, tagged)
            if before is not None and after is None:
                hidden.update(range(age, stop))
            elif before is None and after is not None:
                added.update(range(age, stop))
            elif before is not None and after is not None and before[1] != after[1]:
                score_changed.update(range(age, stop))
    return hidden, added, score_changed


def recommend_services(matches, age: int, lives_alone: bool | None):
    ranked = []
    for candidate, region_reason, region_scope in matches:
        checked = _age_result(
            candidate.name,
            candidate.target_text,
            age,
            candidate.age_groups,
            "중장년" in candidate.life_stages,
        )
        if checked is None:
            continue
        note, score = checked
        reasons = [region_reason]
        if note:
            reasons.append(note)
        elif age < _OLDER_ADULT:
            reasons.append(
                "복지로에서 중장년 대상으로도 분류된 사업이에요. 세부 조건을 확인해 주세요."
            )
        if lives_alone is True and _ALONE.search(
            f"{candidate.name} {candidate.target_text}"
        ):
            reasons.append(
                "독거·1인 가구 관련 안내가 있어요. 세부 조건을 확인해 주세요."
            )
            score += 1
        ranked.append((SCOPE_ORDER[region_scope], -score, candidate, reasons))
    ranked.sort(key=lambda item: (item[0], item[1], item[2].name, item[2].serv_id))
    return [(candidate, reasons) for _, _, candidate, reasons in ranked]
