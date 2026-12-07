from typing import Literal, Optional

from pydantic import BaseModel, Field

ContentId = Literal["lightning", "idea_contest"]
PrizeKind = Literal["point", "ticket", "goods", "avatar_voucher"]


class ContentPrizeIn(BaseModel):
    slot: int = Field(ge=1, le=7)          # 번개 피하기: 단계 · 공모전: 등수
    kind: PrizeKind
    amount: int = Field(default=0, ge=0, le=10_000_000)   # 쌀포인트 P · 쌀 응모권 장수 (실제 상품 · 교환권은 무시)
    catalog_item_id: Optional[int] = None                  # 실제 상품 — 등록 상품 id
    name: Optional[str] = Field(default=None, max_length=200)   # 실제 상품 표시 이름 (비우면 등록 상품 이름)


class ContentPrizesUpdate(BaseModel):
    prizes: list[ContentPrizeIn]


class ContentPrizeOut(BaseModel):
    slot: int
    kind: PrizeKind
    amount: int
    name: str
    image_url: Optional[str] = None
    catalog_item_id: Optional[int] = None
    stock: Optional[int] = None   # 실제 상품의 지금 재고


class ContentPrizesResponse(BaseModel):
    content: ContentId
    slots: int                         # 칸 수 (번개 7 · 공모전 3)
    prizes: list[ContentPrizeOut]      # 등록된 칸
    defaults: list[ContentPrizeOut]    # 공모전 — 아무것도 등록 안 했을 때 시상에 쓰는 기본 상품
