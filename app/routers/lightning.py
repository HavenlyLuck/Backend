# app/routers/lightning.py — 번개 피하기 컨텐츠 (app/crud/lightning.py)
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_optional_user
from app.crud import lightning as lightning_crud
from app.database import get_db
from app.models.user import User
from app.schemas.lightning import LightningActionResponse, LightningDodgeRequest, LightningStatusResponse

router = APIRouter()


# 참가비 · 단계별 상품 · (로그인했으면) 진행 중인 판과 내 쌀포인트
@router.get("", response_model=LightningStatusResponse)
def get_lightning(db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_user)):
    return lightning_crud.get_status(db, user.user_id if user else None)


# 새 판 시작 — 쌀포인트 1,000P 차감 (진행 중인 판이 있으면 그 판을 이어서)
@router.post("/start", response_model=LightningActionResponse)
def start_game(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return lightning_crud.start(db, user.user_id)
    except lightning_crud.LightningError as e:
        raise HTTPException(status_code=400, detail=str(e))


# 좌/우 중 한 쪽으로 피하기 — 번개 쪽은 서버가 50%로 정한다
@router.post("/dodge", response_model=LightningActionResponse)
def dodge(body: LightningDodgeRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return lightning_crud.dodge(db, user.user_id, body.side)
    except lightning_crud.LightningError as e:
        raise HTTPException(status_code=400, detail=str(e))


# 상품받기 — 지금 단계 상품을 받고 끝
@router.post("/claim", response_model=LightningActionResponse)
def claim(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return lightning_crud.claim(db, user.user_id)
    except lightning_crud.LightningError as e:
        raise HTTPException(status_code=400, detail=str(e))
