from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

Tier = Literal["SS", "S", "A+", "A", "B", "C"]
RewardKind = Literal["point", "ticket", "goods"]
PayMethod = Literal["card", "point", "ticket"]


class FishingTierPublic(BaseModel):
    tier: Tier
    fish_name: str
    reward_kind: RewardKind
    reward_amount: int
    reward_name: str
    reward_image_url: Optional[str] = None
    weight_ppm: int                  # 확률 (백만분율) — 화면은 /10,000 해서 % 로 보여준다


class FishingPity(BaseModel):
    count: int                       # 이 횟수째는 S 확정
    progress: int                    # S 이상 없이 던진 횟수


class FishingConfigResponse(BaseModel):
    price: int
    ticket_price: int
    pay_methods: list[PayMethod]
    open: bool
    closed_reason: Optional[str] = None
    tiers: list[FishingTierPublic]
    ss_remaining: Optional[int] = None   # 운룡 시즌 재고 (None = 제한 없음)
    pity: Optional[FishingPity] = None


class FishingCastResult(BaseModel):
    cast_id: int
    payment_id: Optional[str] = None
    pay_method: PayMethod
    tier: Tier
    fish_name: str
    reward_kind: RewardKind
    reward_amount: int
    reward_name: str
    reward_image_url: Optional[str] = None
    tease: bool                      # 처음엔 B 색으로 보였다가 진짜 색으로 (위로만)
    pity: bool
    created_at: datetime
    revealed: bool


class FishingCastRequest(BaseModel):
    pay_method: Literal["point", "ticket"]
    idempotency_key: str


class FishingHistoryResponse(BaseModel):
    total: int
    counts: dict[str, int]
    casts: list[FishingCastResult]


class FishingLegend(BaseModel):
    cast_id: int
    tier: Tier
    fish_name: str
    reward_name: str
    nickname: Optional[str] = None
    created_at: datetime


class FishingTierAdmin(BaseModel):
    tier: Tier
    fish_name: str
    reward_kind: RewardKind
    reward_amount: int = 0
    catalog_item_id: Optional[int] = None
    reward_name: Optional[str] = None
    reward_image_url: Optional[str] = None
    weight_ppm: int
    season_stock: Optional[int] = None
    stock: Optional[int] = None      # 실제 상품 재고 (조회 때만)


class FishingAdminResponse(BaseModel):
    saved: bool
    tiers: list[FishingTierAdmin]
    problem: Optional[str] = None
    closed_reason: Optional[str] = None
    price: int
    pay_methods: list[PayMethod]
    pity_enabled: bool
    pity_count: int


class FishingAdminSave(BaseModel):
    tiers: list[FishingTierAdmin]
