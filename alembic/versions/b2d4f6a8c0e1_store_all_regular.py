"""상점 한정 상품 없애기 — 모든 상점 상품을 일반(개수 없이 계속 판매)으로

- 재고가 남은 한정 상품 → 일반으로 (개수 0, 계속 판매)
- 재고가 0인 한정 상품(다 팔렸거나 응모로 넘어간 상품) → 판매 종료(deleted_at)
  일반으로 바꾸면 다시 살 수 있게 돼 버려서, 이미 끝난 상품은 내린다
- sale_mode 기본값을 regular로

되돌려도(downgrade) 기본값만 돌아가고, 한정 개수·내린 상품은 되돌리지 않는다.

Revision ID: b2d4f6a8c0e1
Revises: a9c1e3f5b7d8
Create Date: 2026-12-02 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2d4f6a8c0e1'
down_revision: Union[str, Sequence[str], None] = 'a9c1e3f5b7d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SALE_MODE = sa.Enum("limited", "regular", name="store_sale_mode")


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        "UPDATE store_products SET deleted_at = UTC_TIMESTAMP() "
        "WHERE sale_mode = 'limited' AND stock <= 0 AND deleted_at IS NULL"
    )
    op.execute("UPDATE store_products SET sale_mode = 'regular', stock = 0 WHERE sale_mode = 'limited'")
    op.alter_column(
        "store_products", "sale_mode",
        existing_type=SALE_MODE,
        existing_nullable=False,
        server_default="regular",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "store_products", "sale_mode",
        existing_type=SALE_MODE,
        existing_nullable=False,
        server_default="limited",
    )
