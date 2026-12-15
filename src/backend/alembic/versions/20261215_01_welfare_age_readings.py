"""AI readings of welfare age conditions, used by recommendations after approval."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261215_01"
down_revision = "20261206_01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "welfare_age_readings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("content_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("target_text", sa.Text(), nullable=False),
        sa.Column("reader_version", sa.String(32), nullable=False),
        sa.Column("model", sa.String(64)),
        sa.Column("groups", postgresql.JSONB()),
        sa.Column("problems", postgresql.JSONB(), nullable=False),
        sa.Column("error", sa.String(32)),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("review_status", sa.String(16), nullable=False),
        sa.Column(
            "reviewed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "review_status IN ('pending', 'approved', 'rejected')",
            name="ck_welfare_age_review_status",
        ),
        sa.CheckConstraint(
            "(groups IS NULL) = (error IS NOT NULL)", name="ck_welfare_age_result"
        ),
        sa.CheckConstraint(
            "review_status <> 'approved' OR "
            "(groups IS NOT NULL AND jsonb_array_length(problems) = 0)",
            name="ck_welfare_age_approved_usable",
        ),
        sa.CheckConstraint(
            "attempts > 0 AND version > 0", name="ck_welfare_age_counts"
        ),
    )
    op.create_index(
        "ix_welfare_age_readings_last_attempt_at",
        "welfare_age_readings",
        ["last_attempt_at"],
    )


def downgrade():
    op.drop_table("welfare_age_readings")
