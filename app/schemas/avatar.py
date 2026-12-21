from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict

# 픽셀 캐릭터 설정 (아바타 v3) — 프론트 lib/avatar/compose.ts의 AvatarConfig와 같다.
# 머리 모양 + 칸마다 착용한 상점 아이템 id. 예전 v2 설정은 프론트가 읽을 때 v3로 바꿔 그린다.
class AvatarConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: Literal[3] = 3
    hair: Literal["buns", "short"]   # 프론트 shopItems.ts의 HAIRS (무료)
    # 칸마다 착용한 아이템 — 그 칸의 아이템이고, 보유한 것만 착용할 수 있다 (routers/user.py에서 확인)
    set: Optional[str] = None         # 세트 (입으면 상의·하의·모자 대신 세트 그림 — 프론트 compose.ts)
    hairItem: Optional[str] = None    # 상점 머리 (입으면 무료 머리 모양 대신 그린다)
    skin: Optional[str] = None        # 피부색 (안 입으면 기본 피부)
    top: Optional[str] = None         # 상의
    bottom: Optional[str] = None      # 하의
    hat: Optional[str] = None         # 모자
    shoes: Optional[str] = None       # 신발
    held: Optional[str] = None        # 소품 (손에 드는 것)
    back: Optional[str] = None        # 등
    aura: Optional[str] = None        # 오라
    background: Optional[str] = None  # 배경


class AvatarItemResponse(BaseModel):
    item_id: str
    name: str
    price: int   # 쌀포인트
    slot: Literal["set", "hairItem", "skin", "top", "bottom", "hat", "shoes", "held", "back", "aura", "background"]


class AvatarItemPurchaseResponse(BaseModel):
    item_id: str
    points_spent: int
    remaining_ssal_point: int
