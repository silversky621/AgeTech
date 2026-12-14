"""Serve published welfare revisions using the data pipeline's regional matching rules."""

import re
from datetime import date
from types import SimpleNamespace

from agetech_data.welfare.query import SCOPE_ORDER, services_for
from agetech_data.welfare.revision import SOURCES
from sqlalchemy import and_, or_, select

from app.models import WelfareRevision, WelfareService
from app.schemas.catalog import WelfareRecord
from app.services.welfare_age import read_age

RULES_VERSION = "welfare-candidates-v3"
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
    # Earlier central imports stored "central_nationwide" in normalized.scope.
    if service.scope == "central_nationwide":
        return "national"
    return revision.normalized["scope"]


def matching_services(rows, region: str | None, district: str | None, as_of: date):
    # Project the stored revision, rather than normalize its raw data again under
    # possibly newer rules. services_for only reads these regional/period fields.
    candidates = [
        SimpleNamespace(
            row=row,
            serv_id=service.source_id,
            name=revision.title,
            ctpv=revision.normalized.get("ctpv"),
            sgg=revision.normalized.get("sgg"),
            scope=region_scope(service, revision),
            period_end=revision.normalized.get("period_end"),
            quality_flags=revision.normalized.get("quality_flags", []),
            detail_status=revision.detail_state,
        )
        for row in rows
        for service, revision in [row]
    ]
    if region is not None:
        query, matches = services_for(candidates, region, district, as_of=as_of)
        return query.notes, [
            (match["record"].row, match["reason"], match["match"]) for match in matches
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
    return [], [(candidate.row, "", candidate.scope) for candidate in current]


def recommend_services(matches, age: int, lives_alone: bool | None):
    ranked = []
    for row, region_reason, region_scope in matches:
        _, revision = row
        if _STORE_SUPPORT.search(revision.title):
            continue
        reasons = [region_reason]
        score = 0
        age_rule = read_age(revision.target_text, revision.title, age)
        # Hide only when the text clearly states the applicant's age and it does
        # not match; an unclear age condition stays visible with a note.
        if age_rule.certain and age_rule.fits is False:
            continue
        stages = (revision.normalized or {}).get("life_stages") or []
        # The ingested catalog is tagged as older-adult services. For other ages,
        # require age evidence or a matching source life-stage tag.
        if age < _OLDER_ADULT and not (
            age_rule.fits or (age in _MIDDLE_AGE and "중장년" in stages)
        ):
            continue
        if age_rule.certain and age_rule.cue:
            reasons.append(
                f"지원 대상 원문에 ‘{age_rule.cue}’ 안내가 있어요. 세부 조건을 확인해 주세요."
            )
            score += 1
        elif age_rule.cue:
            reasons.append(
                f"지원 대상 원문에 나이 조건(‘{age_rule.cue}’)이 있어요. "
                "본인에게 해당하는지 확인해 주세요."
            )
            if not age_rule.fits:
                score -= 1
        elif age < _OLDER_ADULT:
            reasons.append(
                "복지로에서 중장년 대상으로도 분류된 사업이에요. 세부 조건을 확인해 주세요."
            )
        if lives_alone is True and _ALONE.search(
            f"{revision.title} {revision.target_text}"
        ):
            reasons.append(
                "독거·1인 가구 관련 안내가 있어요. 세부 조건을 확인해 주세요."
            )
            score += 1
        ranked.append((SCOPE_ORDER[region_scope], -score, row, reasons))
    ranked.sort(
        key=lambda item: (item[0], item[1], item[2][1].title, item[2][0].source_id)
    )
    return [(row, reasons) for _, _, row, reasons in ranked]
