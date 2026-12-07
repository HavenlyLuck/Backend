"""
번개 피하기 (컨텐츠) — 쌀포인트 1,000P를 내고 시작한다.
  - 매 단계 좌/우 중 한 쪽을 고르면 서버가 번개 떨어질 쪽을 50%로 정한다. 같은 쪽이면 번개를 맞아 끝(상품 없음).
  - 피하면 그 단계 상품이 걸리고, "상품받기"(그 단계 상품 받고 끝) 또는 "한번 더 제끼기"(다음 단계 도전) 중에 고른다.
  - 7단계까지 피하면 마지막 상품을 자동으로 받는다.
번개 쪽은 서버(secrets)에서만 정한다 — 화면은 결과를 보여주기만 한다.
한 사람이 진행 중인 판은 하나뿐이다 (회원 행을 잠가 동시 요청을 줄 세운다).
"""
import secrets
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.crud import point as point_crud
from app.models.free_ticket import FreeTicket
from app.models.lightning import LightningGame
from app.models.storage import StorageItem
from app.models.user import User

ENTRY_FEE = 1000   # 참가비 (쌀포인트)

# 단계별 상품 — kind: point(쌀포인트 지급) · ticket(쌀 응모권) · avatar_voucher(아바타 교환권) · goods(실물, 보관함으로)
PRIZES: list[dict] = [
    {"stage": 1, "kind": "point", "amount": 500, "name": "500P"},
    {"stage": 2, "kind": "point", "amount": 1500, "name": "1,500P"},
    {"stage": 3, "kind": "avatar_voucher", "amount": 1, "name": "아바타 교환권"},
    {"stage": 4, "kind": "ticket", "amount": 2, "name": "쌀 응모권 2장"},
    {"stage": 5, "kind": "goods", "amount": 1, "name": "치이카와 머리끈"},
    {"stage": 6, "kind": "goods", "amount": 1, "name": "치이카와 인어 시리즈 흔들 피규어"},
    {"stage": 7, "kind": "goods", "amount": 1, "name": "포치타 인형"},
]
MAX_STAGE = len(PRIZES)
SIDES = ("left", "right")


class LightningError(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _lock_user(db: Session, user_id: int) -> None:
    db.query(User.user_id).filter(User.user_id == user_id).with_for_update().first()


def _playing_game(db: Session, user_id: int, for_update: bool = False) -> Optional[LightningGame]:
    q = db.query(LightningGame).filter(LightningGame.user_id == user_id, LightningGame.status == "playing")
    if for_update:
        q = q.with_for_update()
    return q.order_by(LightningGame.game_id.desc()).first()


def prize_for(stage: int) -> Optional[dict]:
    return PRIZES[stage - 1] if 1 <= stage <= MAX_STAGE else None


def game_dict(game: Optional[LightningGame]) -> Optional[dict]:
    if game is None:
        return None
    return {
        "game_id": game.game_id,
        "stage": game.stage,
        "status": game.status,
        "prize_stage": game.prize_stage,
        "last_pick": game.last_pick,
        "last_strike": game.last_strike,
        "current_prize": prize_for(game.stage),
        "next_prize": prize_for(game.stage + 1),
    }


def get_status(db: Session, user_id: Optional[int]) -> dict:
    return {
        "entry_fee": ENTRY_FEE,
        "prizes": PRIZES,
        "game": game_dict(_playing_game(db, user_id)) if user_id else None,
        "balance": point_crud.get_balance(db, user_id) if user_id else None,
    }


# 새 판 시작 — 참가비를 빼고 0단계 판을 만든다. 이미 진행 중인 판이 있으면 돈을 빼지 않고 그 판을 돌려준다
def start(db: Session, user_id: int) -> dict:
    _lock_user(db, user_id)
    game = _playing_game(db, user_id, for_update=True)
    if game is None:
        game = LightningGame(user_id=user_id, entry_fee=ENTRY_FEE, stage=0, status="playing", created_at=_utcnow())
        db.add(game)
        db.flush()
        try:
            point_crud.apply_point_change(
                db, user_id=user_id, amount=-ENTRY_FEE, reason="lightning_entry",
                reference_id=game.game_id, description="번개 피하기 참가",
            )
        except ValueError:
            db.rollback()
            raise LightningError(f"쌀포인트가 부족해요. 참가하려면 {ENTRY_FEE:,}P가 필요해요.")
    db.commit()
    return {**get_status(db, user_id), "result": None}


# 한 단계 도전 — side 쪽으로 피한다. 번개가 같은 쪽이면 lost, 아니면 stage+1 (마지막 단계면 자동으로 상품 지급)
def dodge(db: Session, user_id: int, side: str) -> dict:
    if side not in SIDES:
        raise LightningError("왼쪽 또는 오른쪽을 골라 주세요.")
    _lock_user(db, user_id)
    game = _playing_game(db, user_id, for_update=True)
    if game is None:
        db.rollback()
        raise LightningError("진행 중인 게임이 없어요. 새로 시작해 주세요.")
    if game.stage >= MAX_STAGE:
        db.rollback()
        raise LightningError("이미 마지막 단계까지 피했어요.")

    strike = secrets.choice(SIDES)
    game.last_pick = side
    game.last_strike = strike
    prize = None
    if strike == side:
        game.status = "lost"
        game.ended_at = _utcnow()
        result = "hit"
    else:
        game.stage += 1
        result = "dodged"
        if game.stage == MAX_STAGE:
            prize = _grant(db, game)
    db.commit()
    return {**get_status(db, user_id), "game": game_dict(game), "result": result, "awarded": prize}


# 상품받기 — 지금까지 피한 단계의 상품을 받고 끝
def claim(db: Session, user_id: int) -> dict:
    _lock_user(db, user_id)
    game = _playing_game(db, user_id, for_update=True)
    if game is None:
        db.rollback()
        raise LightningError("진행 중인 게임이 없어요.")
    if game.stage < 1:
        db.rollback()
        raise LightningError("아직 받을 상품이 없어요. 먼저 번개를 피해 주세요.")
    prize = _grant(db, game)
    db.commit()
    return {**get_status(db, user_id), "game": game_dict(game), "result": "claimed", "awarded": prize}


# 지금 단계 상품을 지급하고 판을 끝낸다 (commit은 부른 쪽에서)
def _grant(db: Session, game: LightningGame) -> dict:
    prize = prize_for(game.stage)
    now = _utcnow()
    if prize["kind"] == "point":
        point_crud.apply_point_change(
            db, user_id=game.user_id, amount=prize["amount"], reason="lightning_prize",
            reference_id=game.game_id, description=f"번개 피하기 {game.stage}단계 상품",
        )
    elif prize["kind"] == "ticket":
        db.add_all(FreeTicket(user_id=game.user_id, kind="lightning", created_at=now) for _ in range(prize["amount"]))
    elif prize["kind"] == "goods":
        item = StorageItem(user_id=game.user_id, source="lightning", prize_name=prize["name"], quantity=1)
        db.add(item)
        db.flush()
        game.storage_item_id = item.storage_item_id
    # avatar_voucher: 아직 교환권 기능이 없어 게임 기록(status=claimed, prize_stage=3)으로 남기고 운영자가 지급한다
    game.status = "claimed"
    game.prize_stage = game.stage
    game.ended_at = now
    return prize
