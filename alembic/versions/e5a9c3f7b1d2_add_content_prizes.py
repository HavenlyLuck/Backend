"""컨텐츠 상품 등록 (번개 피하기 · 아이디어 공모전)

- content_prizes: 관리자가 칸(번개 1~7단계 · 공모전 1~3등)마다 거는 상품 — 쌀포인트 · 쌀 응모권 · 실제 상품 · 아바타 교환권
- storage_items.source: idea_contest (공모전 실제 상품) + prize_image_url · catalog_item_id (실제 상품 재고 차감용)
- point_transactions.reason: idea_contest_prize (공모전 쌀포인트 상품)

Revision ID: e5a9c3f7b1d2
Revises: d3b7e1a9c5f2
Create Date: 2026-12-07 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5a9c3f7b1d2'
down_revision: Union[str, Sequence[str], None] = 'd3b7e1a9c5f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_REASONS = ("store_purchase", "admin_grant", "raffle_consolation", "avatar_purchase", "withdrawal",
               "store_discount", "store_discount_refund", "kuji_prize", "storage_convert", "attendance",
               "lightning_entry", "lightning_prize")
NEW_REASONS = OLD_REASONS + ("idea_contest_prize",)
OLD_SOURCES = ("raffle", "store", "kuji", "lightning")
NEW_SOURCES = OLD_SOURCES + ("idea_contest",)


def _alter(table, column, old, new, name):
    op.alter_column(
        table, column,
        existing_type=sa.Enum(*old, name=name),
        type_=sa.Enum(*new, name=name),
        existing_nullable=False,
    )


def upgrade() -> None:
    """Upgrade schema."""
    _alter("point_transactions", "reason", OLD_REASONS, NEW_REASONS, "point_transaction_reason")
    _alter("storage_items", "source", OLD_SOURCES, NEW_SOURCES, "storage_source")
    op.add_column("storage_items", sa.Column("prize_image_url", sa.String(500), nullable=True))
    op.add_column("storage_items", sa.Column("catalog_item_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_storage_items_catalog_item_id", "storage_items", "inventory_items", ["catalog_item_id"], ["item_id"])
    op.create_index("ix_storage_items_catalog_item_id", "storage_items", ["catalog_item_id"])

    op.create_table(
        "content_prizes",
        sa.Column("content_prize_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("content", sa.Enum("lightning", "idea_contest", name="content_prize_content"), nullable=False),
        sa.Column("slot", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Enum("point", "ticket", "goods", "avatar_voucher", name="content_prize_kind"), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("catalog_item_id", sa.Integer(), sa.ForeignKey("inventory_items.item_id"), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("image_url", sa.String(500), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("content", "slot", name="uq_content_prize_slot"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("content_prizes")
    op.drop_index("ix_storage_items_catalog_item_id", table_name="storage_items")
    op.drop_constraint("fk_storage_items_catalog_item_id", "storage_items", type_="foreignkey")
    op.drop_column("storage_items", "catalog_item_id")
    op.drop_column("storage_items", "prize_image_url")
    # 공모전 실제 상품 · 쌀포인트 상품 기록이 남아 있으면 enum을 줄일 수 없어 번개 피하기 쪽으로 옮긴다
    op.execute("UPDATE storage_items SET source = 'lightning' WHERE source = 'idea_contest'")
    op.execute("UPDATE point_transactions SET reason = 'admin_grant' WHERE reason = 'idea_contest_prize'")
    _alter("storage_items", "source", NEW_SOURCES, OLD_SOURCES, "storage_source")
    _alter("point_transactions", "reason", NEW_REASONS, OLD_REASONS, "point_transaction_reason")
