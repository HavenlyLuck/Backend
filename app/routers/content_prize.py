# app/routers/content_prize.py — 관리자 "상품 게시 > 컨텐츠": 번개 피하기 · 아이디어 공모전 상품 등록 (app/crud/content_prize.py)
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_admin
from app.crud import content_prize as crud
from app.database import get_db
from app.models.user import User
from app.schemas.content_prize import ContentId, ContentPrizesResponse, ContentPrizesUpdate

router = APIRouter()


@router.get("/{content}", response_model=ContentPrizesResponse)
def get_content_prizes(content: ContentId, db: Session = Depends(get_db), _: User = Depends(get_current_admin)):
    return crud.admin_view(db, content)


# 그 컨텐츠의 칸을 통째로 바꾼다 — 빈 목록을 보내면 모두 내린다
@router.put("/{content}", response_model=ContentPrizesResponse)
def put_content_prizes(
    content: ContentId, body: ContentPrizesUpdate,
    db: Session = Depends(get_db), admin: User = Depends(get_current_admin),
):
    try:
        crud.set_prizes(db, content, [p.model_dump() for p in body.prizes], admin.user_id)
    except crud.ContentPrizeError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    return crud.admin_view(db, content)
