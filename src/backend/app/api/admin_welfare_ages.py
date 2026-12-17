"""Admin review of AI age readings; only approved readings change recommendations."""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.auth import AdminAuth, DbSession
from app.core.errors import AppError
from app.models import WelfareAgeReading, WelfareRevision
from app.schemas.catalog import Page
from app.schemas.common import ErrorResponse, SuccessResponse, build_meta
from app.schemas.welfare_age import (
    AgeRange,
    WelfareAgeCommand,
    WelfareAgeItem,
    WelfareAgeQuery,
)
from app.services.welfare_age_reading import content_key
from app.services.welfare_catalog import active_welfare, age_changes

router = APIRouter(
    prefix="/admin/welfare-ages",
    tags=["admin"],
    responses={
        code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 422, 503)
    },
)


def unavailable():
    return AppError(
        503,
        "WELFARE_AGE_UNAVAILABLE",
        "나이 조건 검수를 처리하지 못했어요. 다시 조회해 주세요.",
        retryable=True,
    )


def usable(row) -> bool:
    return row.groups is not None and not row.problems


def published(db, digest=None) -> dict[str, list[bool]]:
    """One middle-age flag per published service sharing a title and target."""
    key = content_key(WelfareRevision.title, WelfareRevision.target_text)
    statement = active_welfare().with_only_columns(
        key, WelfareRevision.normalized["life_stages"], maintain_column_froms=True
    )
    if digest is not None:
        statement = statement.where(key == digest)
    flags = defaultdict(list)
    for content, stages in db.execute(statement):
        flags[content].append("중장년" in (stages or []))
    return flags


def ranges(ages: set[int]) -> list[AgeRange]:
    result = []
    for age in sorted(ages):
        if result and result[-1].end == age - 1:
            result[-1].end = age
        else:
            result.append(AgeRange(start=age, end=age))
    return result


def item(row, flags: list[bool]) -> WelfareAgeItem:
    hidden, added, score_changed = (
        age_changes(row.title, row.target_text, row.groups, flags)
        if usable(row)
        else (set(), set(), set())
    )
    return WelfareAgeItem(
        id=row.id,
        version=row.version,
        title=row.title,
        target_text=row.target_text,
        services=len(flags),
        groups=row.groups,
        problems=row.problems,
        error=row.error,
        model=row.model,
        reader_version=row.reader_version,
        read_at=row.last_attempt_at,
        review_status=row.review_status,
        reviewed_at=row.reviewed_at,
        hidden_ages=ranges(hidden),
        added_ages=ranges(added),
        score_changed_ages=ranges(score_changed),
    )


@router.get("", response_model=SuccessResponse[Page[WelfareAgeItem]])
def list_readings(
    request: Request,
    query: Annotated[WelfareAgeQuery, Query()],
    auth: AdminAuth,
    db: DbSession,
):
    # A few hundred readings at most; filtering in Python keeps hidden_ages exact.
    try:
        flags = published(db)
        rows = [
            row
            for row in db.scalars(select(WelfareAgeReading))
            if row.content_sha256 in flags
        ]
    except SQLAlchemyError:
        raise unavailable() from None
    if query.state == "unusable":
        rows = [row for row in rows if not usable(row)]
    else:
        rows = [row for row in rows if usable(row) and row.review_status == query.state]
    if query.q:
        needle = query.q.casefold()
        rows = [row for row in rows if needle in row.title.casefold()]
    items = [item(row, flags[row.content_sha256]) for row in rows]
    if query.hides_only:
        items = [entry for entry in items if entry.hidden_ages]
    # Readings that would hide a service matter most; review them first.
    items.sort(key=lambda entry: (not entry.hidden_ages, entry.title, str(entry.id)))
    return SuccessResponse(
        data=Page(
            items=items[query.offset : query.offset + query.limit],
            total=len(items),
            offset=query.offset,
            limit=query.limit,
        ),
        meta=build_meta(request),
    )


@router.post("/{reading_id}/review", response_model=SuccessResponse[WelfareAgeItem])
def review_reading(
    reading_id: UUID,
    body: WelfareAgeCommand,
    request: Request,
    auth: AdminAuth,
    db: DbSession,
):
    try:
        row = db.scalar(
            select(WelfareAgeReading)
            .where(WelfareAgeReading.id == reading_id)
            .with_for_update()
        )
        if row is None:
            raise AppError(
                404, "WELFARE_AGE_NOT_FOUND", "나이 조건 정리를 찾을 수 없어요."
            )
        if row.version != body.expected_version:
            raise AppError(
                409,
                "WELFARE_AGE_CHANGED",
                "정리 내용이나 검수 결과가 바뀌었어요. 목록을 새로고침해 주세요.",
            )
        if not usable(row):
            raise AppError(
                409,
                "WELFARE_AGE_UNUSABLE",
                "자동 검증을 통과하지 못한 정리는 검수할 수 없어요.",
            )
        decided = body.status != "pending"
        row.review_status = body.status
        row.reviewed_by = auth.user.id if decided else None
        row.reviewed_at = datetime.now(UTC) if decided else None
        row.version += 1
        db.flush()
        result = item(
            row, published(db, row.content_sha256).get(row.content_sha256, [])
        )
        db.commit()
        return SuccessResponse(data=result, meta=build_meta(request))
    except SQLAlchemyError:
        db.rollback()
        raise unavailable() from None
