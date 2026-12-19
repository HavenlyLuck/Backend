# app/routers/fishing.py — 구름 낚시 컨텐츠 (app/crud/fishing.py)
# 카드 결제는 /payments/prepare (order_type=fishing_cast) → 포트원 → /payments/{id}/complete 에서 등급이 정해지고 지급된다.
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_admin, get_current_user, get_optional_user
from app.crud import fishing as fishing_crud
from app.database import get_db
from app.models.user import User
from app.services.cloudinary import upload_image
from app.schemas.fishing import (
    FishingAdminResponse, FishingAdminSave, FishingCastRequest, FishingCastResult, FishingConfigResponse,
    FishingHistoryResponse, FishingLegend,
)

router = APIRouter()
admin_router = APIRouter()


# 공개 확률표 · 운룡 재고 · 가격 · 결제 수단 (로그인했으면 천장 진행도)
@router.get("/config", response_model=FishingConfigResponse)
def get_config(db: Session = Depends(get_db), user: Optional[User] = Depends(get_optional_user)):
    return fishing_crud.public_config(db, user.user_id if user else None)


# 쌀포인트 · 쌀 응모권으로 던지기 — 설정(FISHING_POINT_PAY_ENABLED 등)을 켰을 때만. 같은 idempotency_key면 같은 결과
@router.post("/cast", response_model=FishingCastResult)
def cast(body: FishingCastRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return fishing_crud.cast_dict(fishing_crud.cast_without_card(db, user.user_id, body.idempotency_key, body.pay_method))
    except fishing_crud.FishingError as e:
        raise HTTPException(status_code=400, detail=str(e))


# 카드 결제로 던진 판의 결과 — 결제 완료 뒤(모바일 결제창에서 돌아왔을 때 등) 화면이 연출할 결과를 가져간다
@router.get("/casts/by-payment/{payment_id}", response_model=FishingCastResult)
def get_cast_by_payment(payment_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cast = fishing_crud.get_cast_by_payment(db, user.user_id, payment_id)
    if not cast:
        raise HTTPException(status_code=404, detail="낚시 결과를 찾을 수 없어요")
    return fishing_crud.cast_dict(cast)


# 결과를 못 보고 나간 판 (없으면 null) — 들어올 때마다 확인해서 이어서 보여준다
@router.get("/unrevealed", response_model=Optional[FishingCastResult])
def get_unrevealed(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cast = fishing_crud.next_unrevealed(db, user.user_id)
    return fishing_crud.cast_dict(cast) if cast else None


# 결과 연출을 다 봤다
@router.post("/casts/{cast_id}/revealed")
def mark_revealed(cast_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not fishing_crud.mark_revealed(db, user.user_id, cast_id):
        raise HTTPException(status_code=404, detail="낚시 결과를 찾을 수 없어요")
    return {"ok": True}


# 마이페이지 "내 조과"
@router.get("/history", response_model=FishingHistoryResponse)
def get_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return fishing_crud.history(db, user.user_id)


# 사이트 공지 — 최근 SS · S를 낚은 사람들
@router.get("/legends", response_model=list[FishingLegend])
def get_legends(limit: int = Query(10, ge=1, le=30), db: Session = Depends(get_db)):
    return fishing_crud.recent_legends(db, limit)


# ---------- 관리자 (/admin/fishing) ----------

@admin_router.get("", response_model=FishingAdminResponse)
def admin_get(db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    return fishing_crud.admin_view(db)


@admin_router.put("", response_model=FishingAdminResponse)
def admin_save(body: FishingAdminSave, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    try:
        return fishing_crud.set_tiers(db, [t.model_dump() for t in body.tiers], admin.user_id)
    except fishing_crud.FishingError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# 상품 사진 올리기 — 주소만 돌려준다. 관리자가 등급 설정을 '저장'해야 그 등급 사진으로 바뀐다 (reward_image_url)
@admin_router.post("/image")
def admin_upload_image(image: UploadFile = File(...), admin: User = Depends(get_current_admin)):
    if not (image.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="사진 파일만 올릴 수 있어요")
    return {"url": upload_image(image, folder="fishing_prizes")}
