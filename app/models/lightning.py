from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Enum, ForeignKey, Integer
from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# 번개 피하기 한 판 (app/crud/lightning.py) — 쌀포인트를 내고 시작해 좌/우 중 번개가 안 떨어질 쪽을 고른다(50%).
#   stage       : 지금까지 피한 단계 수 (0~7). 피할 때마다 +1, 맞으면 그대로 lost
#   status      : playing(진행 중) · claimed(상품 받고 끝) · lost(번개 맞고 끝)
#   prize_stage : 상품을 받은 단계 (claimed일 때만)
#   last_pick / last_strike : 마지막으로 고른 쪽 · 번개가 떨어진 쪽 (left/right) — 기록용
#   storage_item_id : 실물 상품(5~7단계)이면 보관함에 넣은 행
class LightningGame(Base):
    __tablename__ = "lightning_games"
    game_id         = Column(Integer, primary_key=True, autoincrement=True)
    user_id         = Column(Integer, ForeignKey("users.user_id"), nullable=False, index=True)
    entry_fee       = Column(Integer, nullable=False)
    stage           = Column(Integer, nullable=False, default=0)
    status          = Column(Enum("playing", "claimed", "lost", name="lightning_game_status"), nullable=False, default="playing")
    prize_stage     = Column(Integer, nullable=True)
    last_pick       = Column(Enum("left", "right", name="lightning_side"), nullable=True)
    last_strike     = Column(Enum("left", "right", name="lightning_side"), nullable=True)
    storage_item_id = Column(Integer, ForeignKey("storage_items.storage_item_id"), nullable=True)
    created_at      = Column(DateTime, nullable=False, default=_utcnow)
    ended_at        = Column(DateTime, nullable=True)
