"""재고로 되돌리기 · 재고 조정

- storage_items.status: reclaimed (관리자가 보관함 상품을 재고로 되돌림) + reclaimed_at · reclaimed_by
- inventory_adjustments: 재고 조정 기록 (파손 · 분실 · 실사 차이 · 증정 · 기타)

Revision ID: d3b7e1a9c5f2
Revises: c8f2a6d4e1b9
Create Date: 2026-12-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd3b7e1a9c5f2'
down_revision: Union[str, Sequence[str], None] = 'c8f2a6d4e1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_STATUSES = ("ready", "requested", "shipped", "converted")
NEW_STATUSES = OLD_STATUSES + ("reclaimed",)


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "storage_items", "status",
        existing_type=sa.Enum(*OLD_STATUSES, name="storage_status"),
        type_=sa.Enum(*NEW_STATUSES, name="storage_status"),
        existing_nullable=False,
        existing_server_default="ready",
    )
    op.add_column("storage_items", sa.Column("reclaimed_at", sa.DateTime(), nullable=True))
    op.add_column("storage_items", sa.Column("reclaimed_by", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_storage_items_reclaimed_by", "storage_items", "users", ["reclaimed_by"], ["user_id"])

    op.create_table(
        "inventory_adjustments",
        sa.Column("adjustment_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("inventory_items.item_id"), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Enum("damaged", "lost", "count", "giveaway", "other", name="inventory_adjust_reason"), nullable=False),
        sa.Column("memo", sa.String(255), nullable=True),
        sa.Column("admin_id", sa.Integer(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_inventory_adjustments_item_id", "inventory_adjustments", ["item_id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_inventory_adjustments_item_id", table_name="inventory_adjustments")
    op.drop_table("inventory_adjustments")
    # 되돌린 상품은 보관 중으로 돌려놓고 상태 값을 뺀다
    op.execute("UPDATE storage_items SET status = 'ready' WHERE status = 'reclaimed'")
    op.drop_constraint("fk_storage_items_reclaimed_by", "storage_items", type_="foreignkey")
    op.drop_column("storage_items", "reclaimed_by")
    op.drop_column("storage_items", "reclaimed_at")
    op.alter_column(
        "storage_items", "status",
        existing_type=sa.Enum(*NEW_STATUSES, name="storage_status"),
        type_=sa.Enum(*OLD_STATUSES, name="storage_status"),
        existing_nullable=False,
        existing_server_default="ready",
    )
