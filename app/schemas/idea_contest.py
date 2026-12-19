from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel


# 응모작 — 고객 화면에는 닉네임만, 관리자 화면에는 user_id · 가림 여부도
class IdeaEntryResponse(BaseModel):
    entry_id: int
    nickname: str
    category: str   # 아바타 분류 (hat · top · held ...)
    title: str
    description: Optional[str] = None
    image_url: str
    rank: Optional[int] = None
    created_at: datetime
    mine: bool = False
    like_count: int = 0
    liked: bool = False   # 로그인한 사람이 좋아요를 눌렀는지


class IdeaLikeResponse(BaseModel):
    entry_id: int
    like_count: int
    liked: bool


class IdeaAdminEntryResponse(IdeaEntryResponse):
    user_id: int
    hidden: bool


# 등수별 상품 — 관리자 "상품 게시 > 컨텐츠"에서 등록 (crud/content_prize.py). ssal_ticket은 쌀 응모권 상품일 때 장수(아니면 0)
class IdeaPrize(BaseModel):
    rank: int
    ssal_ticket: int
    kind: Literal["point", "ticket", "goods", "avatar_voucher"] = "ticket"
    amount: int = 0
    name: str = ""
    image_url: Optional[str] = None


class IdeaWinnersWeek(BaseModel):
    week_start: date
    winners: list[IdeaEntryResponse]


# 이번 주 공모전 — starts_at · ends_at은 UTC (마감 = 다음 월요일 0시, 한국 시간)
class IdeaContestCurrentResponse(BaseModel):
    week_start: date
    starts_at: datetime
    ends_at: datetime
    prizes: list[IdeaPrize]
    max_entries_per_week: int
    my_entry_count: int = 0          # 로그인했으면 이번 주에 올린 수
    entries: list[IdeaEntryResponse]
    recent_winners: list[IdeaWinnersWeek]


class IdeaAdminWeek(BaseModel):
    week_start: date
    entry_count: int
    awarded: bool
    ongoing: bool


class IdeaAwardRequest(BaseModel):
    entry_ids: list[int]                 # 1등부터 차례로 (0~3개)
    fun_entry_id: Optional[int] = None   # 특별 예능상 (고르지 않으면 비움) — 둘 합쳐 1개 이상


class IdeaHideRequest(BaseModel):
    hidden: bool
