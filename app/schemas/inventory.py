from pydantic import BaseModel
from datetime import date, datetime
from typing import Optional, Literal


class InventoryReceiptResponse(BaseModel):
    receipt_id: int
    item_id: int
    quantity: int
    unit_cost: int
    received_at: date
    supplier: Optional[str] = None
    memo: Optional[str] = None
    tax_free: bool = False      # 면세 입고
    created_at: datetime

    class Config:
        from_attributes = True


AdjustReason = Literal["damaged", "lost", "count", "giveaway", "other"]


# 재고 조정 기록 — quantity: + 늘림 / − 줄임
class InventoryAdjustmentResponse(BaseModel):
    adjustment_id: int
    item_id: int
    quantity: int
    reason: AdjustReason
    memo: Optional[str] = None
    admin_id: int
    created_at: datetime

    class Config:
        from_attributes = True


class InventoryAdjustmentCreate(BaseModel):
    item_id: int
    quantity: int            # ± 정수, 0 아님
    reason: AdjustReason
    memo: Optional[str] = None   # reason이 other면 필수


class InventoryAllocationResponse(BaseModel):
    product_type: Literal["raffle", "kuji", "store", "content"]
    product_id: int
    product_name: str
    reserved: int
    sold: int


class InventoryItemResponse(BaseModel):
    item_id: int
    name: str
    image_url: Optional[str] = None
    memo: Optional[str] = None
    description: Optional[str] = None
    total_received: int
    reserved: int
    sold: int
    adjusted: int = 0           # 재고 조정 합계 (±) — available에 이미 더해져 있다
    available: int              # = total_received − reserved − sold + adjusted
    avg_unit_cost: int
    last_received_at: Optional[date] = None
    posted_in: list[str] = []   # 목록에서만: 지금 판매 중인 곳 ("응모", "상점(일반)", "상점(쌀포인트)", "쿠지") — 비면 아무 데도 안 올라감


class InventoryItemDetailResponse(InventoryItemResponse):
    receipts: list[InventoryReceiptResponse]
    adjustments: list[InventoryAdjustmentResponse] = []   # 재고 조정 기록 (최근 것부터)
    allocations: list[InventoryAllocationResponse]


class InventoryReceiptUpdate(BaseModel):
    quantity: Optional[int] = None
    unit_cost: Optional[int] = None
    received_at: Optional[date] = None
    supplier: Optional[str] = None
    memo: Optional[str] = None
    tax_free: Optional[bool] = None


# 품목 이름 · 설명(상품 설명 · 상품정보제공고시) 고치기 — 보낸 칸만 바꾼다
class InventoryItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
