"""번개 피하기 컨텐츠

- lightning_games: 번개 피하기 한 판 (참가비 1,000P, 좌/우 50%, 7단계)
- point_transactions.reason: lightning_entry(참가비) · lightning_prize(쌀포인트 상품)
- free_tickets.kind: lightning (4단계 쌀 응모권)
- storage_items.source: lightning (5~7단계 실물 상품) + prize_name

Revision ID: c8f2a6d4e1b9
Revises: b2d4f6a8c0e1
Create Date: 2026-12-06 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8f2a6d4e1b9'
down_revision: Union[str, Sequence[str], None] = 'b2d4f6a8c0e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_KINDS = ("first_purchase", "referral", "signup_event", "store_purchase", "idea_contest", "storage_convert", "review_photo", "attendance")
NEW_KINDS = OLD_KINDS + ("lightning",)
OLD_REASONS = ("store_purchase", "admin_grant", "raffle_consolation", "avatar_purchase", "withdrawal",
               "store_discount", "store_discount_refund", "kuji_prize", "storage_convert", "attendance")
NEW_REASONS = OLD_REASONS + ("lightning_entry", "lightning_prize")
OLD_SOURCES = ("raffle", "store", "kuji")
NEW_SOURCES = OLD_SOURCES + ("lightning",)


def _alter(table, column, old, new, name):
    op.alter_column(
        table, column,
        existing_type=sa.Enum(*old, name=name),
        type_=sa.Enum(*new, name=name),
        existing_nullable=False,
    )


def upgrade() -> None:
    """Upgrade schema."""
    _alter("free_tickets", "kind", OLD_KINDS, NEW_KINDS, "free_ticket_kind")
    _alter("point_transactions", "reason", OLD_REASONS, NEW_REASONS, "point_transaction_reason")
    _alter("storage_items", "source", OLD_SOURCES, NEW_SOURCES, "storage_source")
    op.add_column("storage_items", sa.Column("prize_name", sa.String(100), nullable=True))
    op.create_table(
        "lightning_games",
        sa.Column("game_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("entry_fee", sa.Integer(), nullable=False),
        sa.Column("stage", sa.Integer(), nullable=False),
        sa.Column("status", sa.Enum("playing", "claimed", "lost", name="lightning_game_status"), nullable=False),
        sa.Column("prize_stage", sa.Integer(), nullable=True),
        sa.Column("last_pick", sa.Enum("left", "right", name="lightning_side"), nullable=True),
        sa.Column("last_strike", sa.Enum("left", "right", name="lightning_side"), nullable=True),
        sa.Column("storage_item_id", sa.Integer(), sa.ForeignKey("storage_items.storage_item_id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_lightning_games_user_id", "lightning_games", ["user_id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_lightning_games_user_id", table_name="lightning_games")
    op.drop_table("lightning_games")
    op.execute("DELETE FROM storage_items WHERE source = 'lightning'")
    op.drop_column("storage_items", "prize_name")
    _alter("storage_items", "source", NEW_SOURCES, OLD_SOURCES, "storage_source")
    op.execute("DELETE FROM point_transactions WHERE reason IN ('lightning_entry', 'lightning_prize')")
    _alter("point_transactions", "reason", NEW_REASONS, OLD_REASONS, "point_transaction_reason")
    op.execute("DELETE FROM free_tickets WHERE kind = 'lightning' AND raffle_entry_id IS NULL")
    _alter("free_tickets", "kind", NEW_KINDS, OLD_KINDS, "free_ticket_kind")
