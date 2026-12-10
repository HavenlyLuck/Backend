"""
번개 피하기 (컨텐츠) — 쌀포인트 1,000P를 내고 시작한다.
  - 매 단계 좌/우 중 한 쪽을 고르면 서버가 번개 떨어질 쪽을 50%로 정한다. 같은 쪽이면 번개를 맞아 끝(상품 없음).
  - 피하면 그 단계 상품이 걸리고, "상품받기"(그 단계 상품 받고 끝) 또는 "한번 더 피하기"(다음 단계 도전) 중에 고른다.
  - 7단계까지 피하면 마지막 상품을 자동으로 받는다.
  - 상품은 관리자가 등록한다 (crud/content_prize.py). 7단계가 다 등록되고 실제 상품 재고가 있어야 새 판을 시작할 수 있다.
번개 쪽은 서버(secrets)에서만 정한다 — 화면은 결과를 보여주기만 한다.
한 사람이 진행 중인 판은 하나뿐이다 (회원 행을 잠가 동시 요청을 줄 세운다).
"""
import secrets
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.crud import content_prize as content_prize_crud
from app.crud import point as point_crud
from app.models.lightning import LightningGame
from app.models.user import User

ENTRY_FEE = 1000   # 참가비 (쌀포인트)

# 단계별 상품은 관리자 "상품 게시 > 컨텐츠"에서 등록한다 (app/crud/content_prize.py) — 7단계가 모두 등록돼야 열린다
MAX_STAGE = content_prize_crud.SLOTS["lightning"]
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


def _prizes(db: Session) -> list[dict]:
    return content_prize_crud.get_prizes(db, "lightning")


def _prize_at(prizes: list[dict], stage: int) -> Optional[dict]:
    return next((p for p in prizes if p["slot"] == stage), None)


# 새 판을 시작할 수 없는 이유 (없으면 None) — 7단계가 다 등록 안 됐거나, 실제 상품 재고가 없을 때
def closed_reason(db: Session, prizes: list[dict]) -> Optional[str]:
    if len(prizes) < MAX_STAGE:
        return "곧 새 상품을 준비해서 열게요. 조금만 기다려 주세요."
    if content_prize_crud.out_of_stock(db, prizes):
        return "상품 재고를 채우는 중이에요. 조금만 기다려 주세요."
    return None


def game_dict(game: Optional[LightningGame], prizes: list[dict]) -> Optional[dict]:
    if game is None:
        return None
    return {
        "game_id": game.game_id,
        "stage": game.stage,
        "status": game.status,
        "prize_stage": game.prize_stage,
        "last_pick": game.last_pick,
        "last_strike": game.last_strike,
        "current_prize": _prize_at(prizes, game.stage),
        "next_prize": _prize_at(prizes, game.stage + 1),
    }


def get_status(db: Session, user_id: Optional[int], game: Optional[LightningGame] = None) -> dict:
    prizes = _prizes(db)
    reason = closed_reason(db, prizes)
    if game is None and user_id:
        game = _playing_game(db, user_id)
    return {
        "entry_fee": ENTRY_FEE,
        "prizes": prizes if len(prizes) >= MAX_STAGE else [],   # 다 등록되기 전에는 보여주지 않는다
        "open": reason is None,
        "closed_reason": reason,
        "game": game_dict(game, prizes),
        "balance": point_crud.get_balance(db, user_id) if user_id else None,
    }


# 새 판 시작 — 참가비를 빼고 0단계 판을 만든다. 이미 진행 중인 판이 있으면 돈을 빼지 않고 그 판을 돌려준다
def start(db: Session, user_id: int) -> dict:
    _lock_user(db, user_id)
    game = _playing_game(db, user_id, for_update=True)
    if game is None:
        reason = closed_reason(db, _prizes(db))
        if reason:
            db.rollback()
            raise LightningError(reason)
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
    return {**get_status(db, user_id, game), "result": result, "awarded": prize}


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
    return {**get_status(db, user_id, game), "result": "claimed", "awarded": prize}


# 지금 단계 상품을 지급하고 판을 끝낸다 (commit은 부른 쪽에서). 진행 중에 상품이 바뀌었으면 지금 등록된 상품으로 준다
def _grant(db: Session, game: LightningGame) -> dict:
    prize = _prize_at(_prizes(db), game.stage)
    if prize is None:
        raise LightningError("상품 정보를 찾을 수 없어요. 고객센터로 문의해 주세요.")
    storage_item_id = content_prize_crud.grant(
        db, "lightning", prize, game.user_id, game.game_id, f"번개 피하기 {game.stage}단계 상품",
    )
    if storage_item_id:
        game.storage_item_id = storage_item_id
    # avatar_voucher: 아직 교환권 기능이 없어 게임 기록(status=claimed, prize_stage)으로 남기고 운영자가 지급한다
    game.status = "claimed"
    game.prize_stage = game.stage
    game.ended_at = _utcnow()
    return prize
