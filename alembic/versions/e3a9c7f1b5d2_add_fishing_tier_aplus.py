"""구름 낚시 A+ 등급 (뭔가 하려던 구름)

- fishing_tiers.tier · fishing_casts.tier: A+ 추가 (S와 A 사이)
- 관리자가 이미 등급 설정을 저장해 둔 경우(fishing_tiers에 행이 있음) A+ 행을 확률 0%로 넣는다.
  확률이 0%라 지금 확률은 그대로이고, 관리자 화면에서 A+ 확률을 정하고 다른 등급을 줄여 합계 100%로 맞추면 낚이기 시작한다.

Revision ID: e3a9c7f1b5d2
Revises: d8b3f1a7c2e4
Create Date: 2026-12-19 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e3a9c7f1b5d2'
down_revision: Union[str, Sequence[str], None] = 'd8b3f1a7c2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_TIERS = ("SS", "S", "A", "B", "C")
NEW_TIERS = ("SS", "S", "A+", "A", "B", "C")


def _alter(old, new):
    for table in ("fishing_tiers", "fishing_casts"):
        op.alter_column(table, "tier", existing_type=sa.Enum(*old, name="fishing_tier"),
                        type_=sa.Enum(*new, name="fishing_tier"), existing_nullable=False)


def upgrade() -> None:
    _alter(OLD_TIERS, NEW_TIERS)
    op.execute(
        "INSERT INTO fishing_tiers (tier, fish_name, reward_kind, reward_amount, reward_name, weight_ppm, updated_at) "
        "SELECT 'A+', '뭔가 하려던 구름', 'ticket', 3, '쌀 응모권 3장', 0, UTC_TIMESTAMP() "
        "FROM DUAL WHERE EXISTS (SELECT 1 FROM fishing_tiers) "
        "AND NOT EXISTS (SELECT 1 FROM fishing_tiers WHERE tier = 'A+')"
    )


def downgrade() -> None:
    # A+ 설정 행은 지우고, 이미 낚인 A+ 기록은 A로 남긴다 (등급을 없애야 해서). A+ 확률은 A로 넘겨 합계를 지킨다
    op.execute(
        "UPDATE fishing_tiers a JOIN fishing_tiers p ON p.tier = 'A+' "
        "SET a.weight_ppm = a.weight_ppm + p.weight_ppm WHERE a.tier = 'A'"
    )
    op.execute("DELETE FROM fishing_tiers WHERE tier = 'A+'")
    op.execute("UPDATE fishing_casts SET tier = 'A' WHERE tier = 'A+'")
    _alter(NEW_TIERS, OLD_TIERS)
