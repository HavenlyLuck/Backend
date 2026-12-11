"""회원가입 이벤트 코드 (인플루언서 홍보)

- users.signup_event_code: 가입할 때 넣은 이벤트 코드 (코드별 가입 수 집계)
- free_tickets.kind: event_code (이벤트 코드로 받은 쌀 응모권 1장)

Revision ID: c5e7a9b1d3f6
Revises: a8d4e2c6f9b3
Create Date: 2026-12-11 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c5e7a9b1d3f6'
down_revision: Union[str, Sequence[str], None] = 'a8d4e2c6f9b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_KINDS = ("first_purchase", "referral", "signup_event", "store_purchase", "idea_contest", "storage_convert",
             "review_photo", "attendance", "lightning", "fishing")
NEW_KINDS = OLD_KINDS + ("event_code",)


def _alter(old, new):
    op.alter_column("free_tickets", "kind", existing_type=sa.Enum(*old, name="free_ticket_kind"),
                    type_=sa.Enum(*new, name="free_ticket_kind"), existing_nullable=False)


def upgrade() -> None:
    _alter(OLD_KINDS, NEW_KINDS)
    op.add_column("users", sa.Column("signup_event_code", sa.String(20), nullable=True))
    op.create_index("ix_users_signup_event_code", "users", ["signup_event_code"])


def downgrade() -> None:
    op.drop_index("ix_users_signup_event_code", table_name="users")
    op.drop_column("users", "signup_event_code")
    # 이벤트 코드 응모권 중 아직 안 쓴 것은 지우고, 이미 응모에 쓴 것은 오픈 이벤트 선물로 남긴다 (종류를 없애야 해서)
    op.execute("DELETE FROM free_tickets WHERE kind = 'event_code' AND raffle_entry_id IS NULL")
    op.execute("UPDATE free_tickets SET kind = 'signup_event' WHERE kind = 'event_code'")
    _alter(NEW_KINDS, OLD_KINDS)
