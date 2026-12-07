from typing import Literal, Optional

from pydantic import BaseModel


class LightningPrize(BaseModel):
    stage: int
    kind: Literal["point", "ticket", "avatar_voucher", "goods"]
    amount: int
    name: str


class LightningGameResponse(BaseModel):
    game_id: int
    stage: int                      # 지금까지 피한 단계 수 (0~7)
    status: Literal["playing", "claimed", "lost"]
    prize_stage: Optional[int] = None
    last_pick: Optional[Literal["left", "right"]] = None
    last_strike: Optional[Literal["left", "right"]] = None
    current_prize: Optional[LightningPrize] = None   # 지금 받으면 받는 상품 (stage 0이면 없음)
    next_prize: Optional[LightningPrize] = None      # 한 번 더 피하면 걸리는 상품


class LightningStatusResponse(BaseModel):
    entry_fee: int
    prizes: list[LightningPrize]
    game: Optional[LightningGameResponse] = None   # 진행 중인 판 (없으면 null)
    balance: Optional[int] = None                  # 내 쌀포인트 (로그인 안 했으면 null)


# 시작 · 피하기 · 상품받기 결과 — result: dodged(피함) · hit(맞음) · claimed(상품 받음)
class LightningActionResponse(LightningStatusResponse):
    result: Optional[Literal["dodged", "hit", "claimed"]] = None
    awarded: Optional[LightningPrize] = None


class LightningDodgeRequest(BaseModel):
    side: Literal["left", "right"]
