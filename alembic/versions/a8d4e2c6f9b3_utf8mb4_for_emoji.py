"""이모지 저장 — 문자 설정이 utf8(utf8mb3)인 테이블을 utf8mb4로 바꾼다

후기 내용에 이모지(🩵💙)가 들어가면 utf8(3바이트) 테이블이 저장을 거부해 500 에러가 났다.
후기만이 아니라 문의 · 닉네임 · 배송지 등 사람이 직접 쓰는 글은 어디든 이모지가 들어올 수 있어서
이 DB의 utf8mb4가 아닌 테이블을 모두 바꾸고, 앞으로 만드는 테이블도 utf8mb4가 되게 DB 기본값도 바꾼다.

정렬 규칙(collation)은 이미 utf8mb4인 테이블이 쓰는 것을 따른다 (서로 다르면 문자열 비교 · 조인에서
"Illegal mix of collations" 에러가 날 수 있어서). utf8mb4 테이블이 하나도 없으면 서버 기본값을 쓴다.

테이블마다 ALTER TABLE ... CONVERT TO가 테이블을 다시 쓰므로, 행이 많은 테이블은 잠깐 잠길 수 있다.

Revision ID: a8d4e2c6f9b3
Revises: f7c2d9b4a6e1
Create Date: 2026-12-11 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a8d4e2c6f9b3'
down_revision: Union[str, Sequence[str], None] = 'f7c2d9b4a6e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _collation(conn) -> str:
    existing = conn.execute(sa.text(
        "SELECT TABLE_COLLATION, COUNT(*) AS n FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE' AND TABLE_COLLATION LIKE 'utf8mb4%' "
        "GROUP BY TABLE_COLLATION ORDER BY n DESC LIMIT 1"
    )).scalar()
    if existing:
        return existing
    return conn.execute(sa.text(
        "SELECT DEFAULT_COLLATION_NAME FROM information_schema.CHARACTER_SETS WHERE CHARACTER_SET_NAME = 'utf8mb4'"
    )).scalar()


def upgrade() -> None:
    conn = op.get_bind()
    collation = _collation(conn)
    if not collation or not collation.replace('_', '').isalnum():
        raise RuntimeError(f"utf8mb4 정렬 규칙을 찾지 못했어요: {collation!r}")

    # 정렬 규칙까지 하나로 맞춘다 — 외래 키로 이어진 문자열 열(예: fishing_casts.payment_id → payments.payment_id)은
    # 양쪽 문자 설정 · 정렬 규칙이 같아야 해서, 일부만 바꾸면 외래 키가 어긋난다
    tables = [r[0] for r in conn.execute(sa.text(
        "SELECT TABLE_NAME FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE' "
        "AND (TABLE_COLLATION IS NULL OR TABLE_COLLATION <> :c)"
    ), {"c": collation})]
    # 테이블 기본값은 맞아도 열만 다르게 남아 있는 경우까지
    tables += [r[0] for r in conn.execute(sa.text(
        "SELECT DISTINCT c.TABLE_NAME FROM information_schema.COLUMNS c "
        "JOIN information_schema.TABLES t ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME "
        "WHERE c.TABLE_SCHEMA = DATABASE() AND t.TABLE_TYPE = 'BASE TABLE' "
        "AND c.COLLATION_NAME IS NOT NULL AND c.COLLATION_NAME <> :c"
    ), {"c": collation}) if r[0] not in tables]

    op.execute(f"ALTER DATABASE CHARACTER SET utf8mb4 COLLATE {collation}")
    # 외래 키로 이어진 테이블은 한 번에 하나씩만 바꿀 수 있어서, 바꾸는 동안 외래 키 검사를 잠시 끈다
    # (모두 바꾸고 나면 양쪽이 다시 같아진다). 이 연결에서만 꺼진다
    op.execute("SET FOREIGN_KEY_CHECKS = 0")
    try:
        for name in tables:
            op.execute(f"ALTER TABLE `{name}` CONVERT TO CHARACTER SET utf8mb4 COLLATE {collation}")
    finally:
        op.execute("SET FOREIGN_KEY_CHECKS = 1")


def downgrade() -> None:
    # 되돌리지 않는다 — utf8로 되돌리면 이미 저장된 이모지가 깨지거나 변환이 실패한다
    pass
