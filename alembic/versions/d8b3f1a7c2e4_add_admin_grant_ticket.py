"""쌀 응모권 관리자 지급 종류 (admin_grant)

- free_tickets.kind: admin_grant (운영자가 DB로 직접 넣어 주는 쌀 응모권 — 보관함에 "운영자 지급"으로 보인다)

Revision ID: d8b3f1a7c2e4
Revises: c5e7a9b1d3f6
Create Date: 2026-12-16 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd8b3f1a7c2e4'
down_revision: Union[str, Sequence[str], None] = 'c5e7a9b1d3f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_KINDS = ("first_purchase", "referral", "signup_event", "store_purchase", "idea_contest", "storage_convert",
             "review_photo", "attendance", "lightning", "fishing", "event_code")
NEW_KINDS = OLD_KINDS + ("admin_grant",)


def _alter(old, new):
    op.alter_column("free_tickets", "kind", existing_type=sa.Enum(*old, name="free_ticket_kind"),
                    type_=sa.Enum(*new, name="free_ticket_kind"), existing_nullable=False)


def upgrade() -> None:
    _alter(OLD_KINDS, NEW_KINDS)


def downgrade() -> None:
    # 관리자 지급 응모권 중 아직 안 쓴 것은 지우고, 이미 쓴 것은 오픈 이벤트 선물로 남긴다 (종류를 없애야 해서)
    op.execute("DELETE FROM free_tickets WHERE kind = 'admin_grant' AND raffle_entry_id IS NULL AND fishing_cast_id IS NULL")
    op.execute("UPDATE free_tickets SET kind = 'signup_event' WHERE kind = 'admin_grant'")
    _alter(NEW_KINDS, OLD_KINDS)
