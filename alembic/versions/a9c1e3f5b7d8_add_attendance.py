"""출석체크 이벤트

- attendance_checks: 한국 날짜로 하루 한 번 출석 기록 (10칸 출석판의 몇 번째 칸인지)
- point_transactions.reason: attendance (출석 1번마다 쌀포인트 500P)
- free_tickets.kind: attendance (10일 연속 출석하면 쌀 응모권 1장)

Revision ID: a9c1e3f5b7d8
Revises: f1a3c5e7b9d2
Create Date: 2026-12-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9c1e3f5b7d8'
down_revision: Union[str, Sequence[str], None] = 'f1a3c5e7b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_KINDS = ("first_purchase", "referral", "signup_event", "store_purchase", "idea_contest", "storage_convert", "review_photo")
NEW_KINDS = OLD_KINDS + ("attendance",)
OLD_REASONS = ("store_purchase", "admin_grant", "raffle_consolation", "avatar_purchase", "withdrawal",
               "store_discount", "store_discount_refund", "kuji_prize", "storage_convert")
NEW_REASONS = OLD_REASONS + ("attendance",)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "attendance_checks",
        sa.Column("attendance_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("check_date", sa.Date(), nullable=False),
        sa.Column("streak_day", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "check_date", name="uq_attendance_user_date"),
    )
    op.create_index("ix_attendance_checks_user_id", "attendance_checks", ["user_id"])
    op.alter_column(
        "free_tickets", "kind",
        existing_type=sa.Enum(*OLD_KINDS, name="free_ticket_kind"),
        type_=sa.Enum(*NEW_KINDS, name="free_ticket_kind"),
        existing_nullable=False,
    )
    op.alter_column(
        "point_transactions", "reason",
        existing_type=sa.Enum(*OLD_REASONS, name="point_transaction_reason"),
        type_=sa.Enum(*NEW_REASONS, name="point_transaction_reason"),
        existing_nullable=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM point_transactions WHERE reason = 'attendance'")
    op.alter_column(
        "point_transactions", "reason",
        existing_type=sa.Enum(*NEW_REASONS, name="point_transaction_reason"),
        type_=sa.Enum(*OLD_REASONS, name="point_transaction_reason"),
        existing_nullable=False,
    )
    op.execute("DELETE FROM free_tickets WHERE kind = 'attendance' AND raffle_entry_id IS NULL")
    op.alter_column(
        "free_tickets", "kind",
        existing_type=sa.Enum(*NEW_KINDS, name="free_ticket_kind"),
        type_=sa.Enum(*OLD_KINDS, name="free_ticket_kind"),
        existing_nullable=False,
    )
    op.drop_index("ix_attendance_checks_user_id", table_name="attendance_checks")
    op.drop_table("attendance_checks")
