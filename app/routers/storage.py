# app/routers/storage.py
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Literal
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.dependencies import get_current_user, get_current_admin
from app.models.user import User
from app.schemas.storage import StorageItemResponse, AdminShippingItemResponse, AdminCompleteRequest, AdminShipRequest, TrackingResponse
from app.crud import storage as storage_crud
from app.crud import payment as payment_crud
from app.services import tracker

router = APIRouter()

# 내 보관함 — 당첨된 응모 상품과 상점에서 구매한 상품
@router.get("/me", response_model=list[StorageItemResponse])
def get_my_storage(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return storage_crud.get_user_storage_items(db, user.user_id)


# 배송 신청은 배송비 카드 결제로 한다 — POST /payments/prepare (order_type=shipping_fee) → 결제 → /payments/{id}/complete 에서 접수

# 배송 조회 (스마트택배) — 내가 받은 송장만 조회할 수 있다. 배송완료가 확인되면 그 송장의 상품을 배송 완료로 표시
@router.get("/tracking", response_model=TrackingResponse)
def track_my_parcel(
    carrier: str = Query(...),
    tracking_number: str = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    items = storage_crud.get_user_items_by_tracking(db, user.user_id, carrier, tracking_number.strip())
    if not items:
        raise HTTPException(status_code=404, detail="내 배송 내역에 없는 송장번호예요")
    try:
        result = tracker.track(carrier, tracking_number)
    except tracker.TrackerNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except tracker.TrackerError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if result["complete"]:
        storage_crud.mark_delivered(db, items)
    return result


# 배송 신청 취소 — 발송 전(requested)인 상품만. 같은 배송비로 같이 신청한 상품은 함께 보관 중으로 돌아가고 배송비를 환불한다
@router.post("/{storage_item_id}/cancel-shipping", response_model=list[StorageItemResponse])
def cancel_shipping(
    storage_item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        payment_id = storage_crud.cancel_shipping(db, user.user_id, storage_item_id)
    except LookupError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e))
    except storage_crud.StorageCancelError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    # 포트원 환불이 지금 실패해도 cancel_requested로 남아 주기 작업이 다시 시도한다
    if payment_id:
        payment_crud.try_cancel_payment(db, payment_id)
    return storage_crud.get_user_storage_items(db, user.user_id)



# 보관함에서 상점 구매 취소 — 배송 신청 전인 카드 결제 상점 구매만 (쌀포인트 구매는 취소 불가)
@router.post("/{storage_item_id}/cancel", response_model=list[StorageItemResponse])
def cancel_store_purchase(
    storage_item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        payment_id = storage_crud.cancel_store_purchase(db, user.user_id, storage_item_id)
    except LookupError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e))
    except storage_crud.StorageCancelError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    # 포트원 환불이 지금 실패해도 cancel_requested로 남아 주기 작업이 다시 시도한다
    payment_crud.try_cancel_payment(db, payment_id)
    return storage_crud.get_user_storage_items(db, user.user_id)



# 관리자 배송 관리 — 배송 신청된(requested) / 발송 완료된(shipped) 보관함 상품, 오래 기다린 신청부터
@router.get("/admin", response_model=list[AdminShippingItemResponse])
def get_admin_shipping_items(
    status: Literal["requested", "shipped"] = Query("requested"),
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    return storage_crud.get_admin_shipping_items(db, status)


# 관리자 배송완료 처리 전 확인 — 고른 보관함 상품의 받는 사람 · 배송지 · 택배사 · 송장 (GET /storage/admin/items?ids=1&ids=2)
@router.get("/admin/items", response_model=list[AdminShippingItemResponse])
def get_admin_items(
    ids: list[int] = Query(...),
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    if len(ids) > 200:
        raise HTTPException(status_code=400, detail="한 번에 200개까지 볼 수 있어요")
    return storage_crud.get_admin_items_by_ids(db, list(set(ids)))


# 관리자 발송 처리 — 같은 박스로 보낸 상품들에 택배사 · 송장번호를 넣고 발송 완료로 바꾼다.
# 택배사가 "직접 전달"이면 송장번호 없이 받고, 알림톡 · 배송 조회 없이 바로 배송 완료(delivered_at = 지금)
@router.post("/admin/ship", response_model=list[AdminShippingItemResponse])
def mark_items_shipped(
    payload: AdminShipRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    ids = set(payload.storage_item_ids)
    carrier = payload.carrier.strip()
    tracking_number = payload.tracking_number.strip()
    if not ids:
        raise HTTPException(status_code=400, detail="발송 처리할 상품을 선택해주세요")
    direct = carrier == storage_crud.DIRECT_HANDOFF   # 직접 전달은 송장번호 없이 받는다
    if not carrier or (not tracking_number and not direct):
        raise HTTPException(status_code=400, detail="택배사와 송장번호를 입력해주세요")

    items = storage_crud.get_items_for_update(db, list(ids))
    if len(items) != len(ids):
        db.rollback()
        raise HTTPException(status_code=404, detail="찾을 수 없는 상품이 포함되어 있습니다")
    if any(item.status != "requested" for item in items):
        db.rollback()
        raise HTTPException(status_code=400, detail="배송 신청 상태가 아닌 상품이 포함되어 있습니다")

    storage_crud.mark_shipped(db, items, carrier[:30], tracking_number[:50])
    return storage_crud.get_admin_shipping_items(db, "shipped")


# 배송완료 처리 (관리자) — 상품 게시 > 판매완료에서. 배송 신청을 안 했어도 '직접 전달'로 바로 배송 완료가 된다
@router.post("/admin/complete")
def complete_storage_items(
    payload: AdminCompleteRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    ids = set(payload.storage_item_ids)
    if not ids:
        raise HTTPException(status_code=400, detail="배송완료 처리할 상품을 선택해주세요")
    items = storage_crud.get_items_for_update(db, list(ids))
    if len(items) != len(ids):
        db.rollback()
        raise HTTPException(status_code=404, detail="찾을 수 없는 상품이 포함되어 있습니다")
    try:
        done = storage_crud.complete_items(db, items)
    except storage_crud.CompleteError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"completed": done}


# 재고로 되돌리기 (관리자) — 보관 중(ready)인 응모 당첨 · 상점 구매 상품을 고객 보관함에서 빼고 등록 상품 재고로 돌린다.
# 쿠지는 거절. 결제 · 쌀포인트 · 상점 게시 수량은 그대로 (app/crud/storage.reclaim_item)
@router.post("/admin/{storage_item_id}/reclaim", response_model=StorageItemResponse)
def reclaim_storage_item(
    storage_item_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        storage_crud.reclaim_item(db, storage_item_id, admin.user_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except storage_crud.ReclaimError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return storage_crud.get_storage_item_dict(db, storage_item_id)
