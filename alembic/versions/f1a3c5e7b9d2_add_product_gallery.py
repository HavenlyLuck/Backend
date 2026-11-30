"""상품 상세 사진 — 응모 상품 · 상점 상품에 "사진 더 보기" 사진 목록

- raffle_products.gallery_urls, store_products.gallery_urls: 사진 주소 JSON 리스트 (대표 사진 image_url은 그대로)

Revision ID: f1a3c5e7b9d2
Revises: e3a5c7d9f1b4
Create Date: 2026-11-30 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1a3c5e7b9d2'
down_revision: Union[str, Sequence[str], None] = 'e3a5c7d9f1b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("raffle_products", sa.Column("gallery_urls", sa.JSON(), nullable=True))
    op.add_column("store_products", sa.Column("gallery_urls", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("store_products", "gallery_urls")
    op.drop_column("raffle_products", "gallery_urls")
