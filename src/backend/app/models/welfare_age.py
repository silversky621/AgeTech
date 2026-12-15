"""AI readings of welfare age conditions; recommendations use only approved ones."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import Base


class WelfareAgeReading(Base):
    """One reading per distinct title and target text (content_sha256).

    The text is kept as read, so an approval always refers to what the admin saw.
    A failed reading has an error and no groups; only a reading with groups and no
    failed automatic checks can be approved.
    """

    __tablename__ = "welfare_age_readings"
    __table_args__ = (
        CheckConstraint(
            "review_status IN ('pending', 'approved', 'rejected')",
            name="ck_welfare_age_review_status",
        ),
        CheckConstraint(
            "(groups IS NULL) = (error IS NOT NULL)", name="ck_welfare_age_result"
        ),
        CheckConstraint(
            "review_status <> 'approved' OR "
            "(groups IS NOT NULL AND jsonb_array_length(problems) = 0)",
            name="ck_welfare_age_approved_usable",
        ),
        CheckConstraint("attempts > 0 AND version > 0", name="ck_welfare_age_counts"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    content_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(Text)
    target_text: Mapped[str] = mapped_column(Text)
    reader_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(64))
    # None is SQL NULL (a failed reading), not a JSON null.
    groups: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    problems: Mapped[list] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(Integer)
    last_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    # Raised by every new reading and every review, for stale-decision checks.
    version: Mapped[int] = mapped_column(Integer)
    review_status: Mapped[str] = mapped_column(String(16))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
