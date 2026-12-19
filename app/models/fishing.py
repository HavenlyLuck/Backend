from sqlalchemy import Boolean, Column, DateTime, Enum, ForeignKey, Integer, String
from app.database import Base

TIER_ENUM = Enum("SS", "S", "A+", "A", "B", "C", name="fishing_tier")


# 구름 낚시 등급 설정 — 관리자가 등급마다 물고기 이름 · 보상 · 확률 · 시즌 재고를 정한다 (app/crud/fishing.py)
#   weight_ppm  : 확률 (백만분율). 여섯 등급 합계가 1,000,000이어야 열린다
#   reward_kind : point(쌀포인트) · ticket(쌀 응모권) · goods(등록 상품 catalog_item_id 1개 — 실제 재고에서 빠진다)
#   season_stock: 이번 시즌에 낚일 수 있는 남은 마리 수 (NULL = 제한 없음). 낚일 때마다 1씩 줄고, 0이면 구름 낚시가 닫힌다
class FishingTier(Base):
    __tablename__ = "fishing_tiers"
    tier            = Column(TIER_ENUM, primary_key=True)
    fish_name       = Column(String(50), nullable=False)
    reward_kind     = Column(Enum("point", "ticket", "goods", name="fishing_reward_kind"), nullable=False)
    reward_amount   = Column(Integer, nullable=False)
    catalog_item_id = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=True)
    reward_name     = Column(String(200), nullable=False)
    reward_image_url = Column(String(500), nullable=True)
    weight_ppm      = Column(Integer, nullable=False)
    season_stock    = Column(Integer, nullable=True)
    updated_by      = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at      = Column(DateTime, nullable=False)


# 구름 낚시 한 번 던지기 — 결제가 확인되는 순간 서버가 등급을 정하고 보상까지 지급한 기록
#   idempotency_key: 카드 결제는 payment_id, 쌀포인트 · 응모권 결제는 "pt:<회원>:<화면이 만든 키>" — 같은 키로는 한 번만 던진다
#   tease          : A 이상일 때 처음엔 B 색으로 보였다가 바뀌는 연출 (서버가 정해 두어 새로고침해도 같은 연출)
#   pity           : 천장으로 S 확정된 판
#   revealed_at    : 화면에서 결과 연출을 다 본 시각 — 비어 있으면 다음에 들어올 때 이어서 보여준다
class FishingCast(Base):
    __tablename__ = "fishing_casts"
    cast_id          = Column(Integer, primary_key=True, autoincrement=True)
    user_id          = Column(Integer, ForeignKey("users.user_id"), nullable=False, index=True)
    idempotency_key  = Column(String(100), nullable=False, unique=True)
    payment_id       = Column(String(64), ForeignKey("payments.payment_id"), nullable=True, index=True)
    pay_method       = Column(Enum("card", "point", "ticket", name="fishing_pay_method"), nullable=False)
    price            = Column(Integer, nullable=False)
    tier             = Column(TIER_ENUM, nullable=False)
    fish_name        = Column(String(50), nullable=False)
    reward_kind      = Column(Enum("point", "ticket", "goods", name="fishing_reward_kind"), nullable=False)
    reward_amount    = Column(Integer, nullable=False)
    reward_name      = Column(String(200), nullable=False)
    reward_image_url = Column(String(500), nullable=True)
    catalog_item_id  = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=True)
    storage_item_id  = Column(Integer, ForeignKey("storage_items.storage_item_id"), nullable=True)
    tease            = Column(Boolean, nullable=False, default=False)
    pity             = Column(Boolean, nullable=False, default=False)
    created_at       = Column(DateTime, nullable=False, index=True)
    revealed_at      = Column(DateTime, nullable=True)
