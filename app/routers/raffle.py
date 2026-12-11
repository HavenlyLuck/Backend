# app/routers/raffle.py
from fastapi import APIRouter, Depends, Form, File, UploadFile, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional, Literal

from app.database import get_db
from app.core.dependencies import get_current_admin, get_current_user, get_optional_user, has_admin_access
from app.core.config import RAFFLE_TICKET_PRICE, RAFFLE_DURATION_DAYS_OPTIONS
from app.models.user import User
from app.schemas.raffle import (
    RaffleProductResponse, RaffleEntryResponse, MyRaffleEntryResponse, RaffleEntrantResponse,
    RaffleDrawCastResponse, RaffleEntryCancelRequest, RaffleEntryCancelResponse,
    RaffleEntryCreateResponse, FreeTicketEntryRequest, RaffleProductUpdate,
)
from app.services.cloudinary import upload_image
from app.crud import raffle as raffle_crud
from app.crud import payment as payment_crud
from app.crud import inventory as inventory_crud
from app.crud import store as store_crud
from app.crud import gallery as gallery_crud
from app.schemas.gallery import GalleryOrderRequest

router = APIRouter()

# 라플 상품 등록 (관리자 전용) — 등록 시점부터 24시간 응모, 최대 응모권 수는 가격 ÷ 응모권가격으로 자동 계산
@router.post("", response_model=RaffleProductResponse)
def create_raffle_product(
    product_name: str = Form(...),
    description: Optional[str] = Form(None),
    price_krw: int = Form(...),
    image: UploadFile = File(...),
    duration_days: int = Form(1),
    inventory_item_id: Optional[int] = Form(None),
    catalog_item_id: Optional[int] = Form(None),   # 등록 상품 연결 (재고 확인·묶기 없음, 장부용)
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    if price_krw < RAFFLE_TICKET_PRICE:
        raise HTTPException(status_code=400, detail=f"가격은 응모권 가격({RAFFLE_TICKET_PRICE}원) 이상이어야 합니다")
    if duration_days not in RAFFLE_DURATION_DAYS_OPTIONS:
        raise HTTPException(status_code=400, detail=f"응모 기간은 {', '.join(map(str, RAFFLE_DURATION_DAYS_OPTIONS))}일 중에서 선택해야 합니다")

    image_url = upload_image(image)
    try:
        return raffle_crud.create_raffle_product(
            db,
            admin_id=admin.user_id,
            product_name=product_name,
            description=description,
            price_krw=price_krw,
            image_url=image_url,
            duration_days=duration_days,
            inventory_item_id=inventory_item_id,
            catalog_item_id=catalog_item_id,
        )
    except inventory_crud.InventoryError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# 게시 응모 고치기 (관리자) — 보내지 않은 칸은 그대로. 가격 · 마감 기한은 응모권 0장 · open일 때만
@router.patch("/{raffle_product_id}", response_model=RaffleProductResponse)
def update_raffle_product(
    raffle_product_id: int,
    payload: RaffleProductUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        product = raffle_crud.update_raffle_product(db, raffle_product_id, payload.model_dump(exclude_unset=True))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except raffle_crud.RaffleUpdateError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _raffle_detail(db, product)


# 관리자 응모 취소 — 매진 전에만. 응모권 결제는 전액 환불(포트원 취소, 실패하면 주기 작업이 다시 시도)
@router.post("/{raffle_product_id}/cancel", response_model=RaffleProductResponse)
def cancel_raffle_product(raffle_product_id: int, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    try:
        product, payment_ids = raffle_crud.cancel_raffle_by_admin(db, raffle_product_id)
    except LookupError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e))
    except raffle_crud.RaffleCancelError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    for pid in payment_ids:
        payment_crud.try_cancel_payment(db, pid)
    product = raffle_crud.get_raffle_product(db, raffle_product_id)
    product.sold_slots = raffle_crud.get_sold_ticket_count(db, raffle_product_id)
    return product


# 라플 상품 목록 조회
@router.get("", response_model=list[RaffleProductResponse])
def list_raffle_products(
    status: Optional[Literal["open", "completed", "cancelled"]] = Query(None),
    db: Session = Depends(get_db),
):
    products = raffle_crud.get_raffle_products(db, status=status)
    sold_map = raffle_crud.get_sold_ticket_counts(db, [p.raffle_product_id for p in products])
    for p in products:
        p.sold_slots = sold_map.get(p.raffle_product_id, 0)
    raffle_crud.attach_winner_nicknames(db, products)
    return products


# 마감됐지만 아직 추첨하지 않은 상품 목록 (관리자 추첨 화면용) — {raffle_product_id}보다 먼저 등록해야 경로가 겹치지 않는다
@router.get("/pending-draw", response_model=list[RaffleProductResponse])
def list_pending_draw_products(db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    products = raffle_crud.get_closed_undrawn_products(db)
    sold_map = raffle_crud.get_sold_ticket_counts(db, [p.raffle_product_id for p in products])
    for p in products:
        p.sold_slots = sold_map.get(p.raffle_product_id, 0)
    return products


# 라플 상품 상세 조회
@router.get("/{raffle_product_id}", response_model=RaffleProductResponse)
def get_raffle_product(raffle_product_id: int, db: Session = Depends(get_db)):
    product = raffle_crud.get_raffle_product(db, raffle_product_id)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    return _raffle_detail(db, product)


def _raffle_detail(db: Session, product) -> RaffleProductResponse:
    product.sold_slots = raffle_crud.get_sold_ticket_count(db, product.raffle_product_id)
    raffle_crud.attach_winner_nicknames(db, [product])
    response = RaffleProductResponse.model_validate(product)
    # 상점 상품에서 열린 전환 모금 응모는 자기 상세 사진이 없으면 그 상점 상품의 사진을 보여 준다
    if not response.gallery_urls and product.funding_store_product_id:
        store_product = store_crud.get_store_product(db, product.funding_store_product_id, include_deleted=True)
        response.gallery_urls = gallery_crud.gallery_of(store_product) if store_product else []
    return response


# ── 사진 관리 (관리자) — 대표 사진 바꾸기, 상세 사진 올리기 · 순서 바꾸기 · 빼기 (app/crud/gallery.py)
def _raffle_for_edit(db: Session, raffle_product_id: int):
    product = raffle_crud.get_raffle_product(db, raffle_product_id)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    return product


@router.put("/{raffle_product_id}/image", response_model=RaffleProductResponse)
def replace_raffle_image(raffle_product_id: int, image: UploadFile = File(...), db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    product = _raffle_for_edit(db, raffle_product_id)
    gallery_crud.replace_main_image(product, image, folder="raffle_products")
    db.commit()
    return _raffle_detail(db, product)


@router.post("/{raffle_product_id}/gallery", response_model=RaffleProductResponse)
def add_raffle_gallery(raffle_product_id: int, images: list[UploadFile] = File(...), db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    product = _raffle_for_edit(db, raffle_product_id)
    gallery_crud.add_images(product, images, folder="raffle_products")
    db.commit()
    return _raffle_detail(db, product)


@router.put("/{raffle_product_id}/gallery", response_model=RaffleProductResponse)
def set_raffle_gallery(raffle_product_id: int, body: GalleryOrderRequest, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    product = _raffle_for_edit(db, raffle_product_id)
    gallery_crud.set_order(product, body.urls)
    db.commit()
    return _raffle_detail(db, product)


# 응모 참여(응모권 결제)는 /payments 에서 처리한다 (app/routers/payment.py)


# 내 응모 취소 — 매진 전에만. 고른 장수(없으면 전부)만큼 최근 응모권부터 취소하고 카드 결제를 환불한다(포트원 결제 취소).
# 환불 요청이 실패해도 응모 취소는 확정되고, 결제 취소는 주기 작업(settle_payments)이 다시 시도한다
@router.post("/{raffle_product_id}/entries/me/cancel", response_model=RaffleEntryCancelResponse)
def cancel_my_raffle_entries(
    raffle_product_id: int,
    body: Optional[RaffleEntryCancelRequest] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        tickets, left, payment_ids, returned = raffle_crud.cancel_my_raffle_entries(
            db, raffle_product_id, user.user_id, body.ticket_count if body else None,
        )
    except LookupError as e:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(e))
    except raffle_crud.RaffleCancelError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    refunded = all([payment_crud.try_cancel_payment(db, pid) for pid in payment_ids])
    return {
        "raffle_product_id": raffle_product_id,
        "cancelled_tickets": tickets,
        "remaining_tickets": left,
        "returned_free_tickets": returned,
        "refunded": refunded,
    }


# 보관함 무료 응모권(첫 구매 선물 · 추천 응모권)으로 결제 없이 응모
@router.post("/{raffle_product_id}/entries/free", response_model=RaffleEntryCreateResponse)
def enter_with_free_tickets(
    raffle_product_id: int,
    body: FreeTicketEntryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        entry = raffle_crud.enter_with_free_tickets(db, raffle_product_id, user.user_id, body.ticket_count)
    except raffle_crud.RaffleEntryError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    entry.total_ticket_count = raffle_crud.get_user_total_ticket_count(db, raffle_product_id, user.user_id)
    return entry


# 특정 응모 상품에 대한 내 응모 내역
@router.get("/{raffle_product_id}/entries/me", response_model=list[RaffleEntryResponse])
def get_my_raffle_entries(
    raffle_product_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return raffle_crud.get_user_raffle_entries(db, raffle_product_id, user.user_id)


# 마이페이지 응모 내역 — 전체 상품에 걸친 내 응모 내역
@router.get("/entries/me", response_model=list[MyRaffleEntryResponse])
def get_my_raffle_entries_all(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return raffle_crud.get_user_raffle_entries_all(db, user.user_id)


# 당첨결과 확인 기록 — 마이페이지에서 결과를 열면 부른다. 여러 번 불러도 처음 확인한 시각이 남는다
@router.post("/{raffle_product_id}/result-checked", status_code=204)
def mark_raffle_result_checked(
    raffle_product_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not raffle_crud.mark_result_checked(db, raffle_product_id, user.user_id):
        raise HTTPException(status_code=404, detail="결과를 확인할 응모가 없습니다")


# 추첨 룰렛 구슬 배치용 — 응모 번호별 총 응모권 수 (관리자 전용)
@router.get("/{raffle_product_id}/entrants", response_model=list[RaffleEntrantResponse])
def get_raffle_entrants(
    raffle_product_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    entrants = raffle_crud.get_entrants(db, raffle_product_id)
    return [{"entry_number": n, "ticket_count": c} for n, c in entrants]


# 번개 추첨 화면용 응모자 목록 — 매진 후(추첨 대기 1분 동안 미리 받아두거나 추첨 후 결과를 볼 때)
# 추첨이 끝난 상품은 누구나(로그인 없이도) 상품 화면에서 추첨 연출을 다시 볼 수 있다 — 당첨자는 상품 정보에도 이미 공개된다.
# 추첨 전(매진 후 1분)에는 이 상품에 응모한 사람(또는 관리자)만 볼 수 있고, 당첨 번호는 추첨이 끝난 뒤에만 내려간다
@router.get("/{raffle_product_id}/draw-cast", response_model=RaffleDrawCastResponse)
def get_raffle_draw_cast(
    raffle_product_id: int,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_user),
):
    product = raffle_crud.get_raffle_product(db, raffle_product_id)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    if product.status != "completed":
        if user is None:
            raise HTTPException(status_code=401, detail="로그인이 필요합니다")
        if not has_admin_access(user) and not raffle_crud.has_entered(db, raffle_product_id, user.user_id):
            raise HTTPException(status_code=403, detail="이 응모에 참여한 사람만 볼 수 있습니다")
    if product.sold_out_at is None and product.status != "completed":
        raise HTTPException(status_code=400, detail="아직 응모권이 매진되지 않았습니다")

    return {
        "raffle_product_id": product.raffle_product_id,
        "sold_out_at": product.sold_out_at,
        "draw_at": raffle_crud.get_draw_at(product),
        "winner_entry_number": product.winner_entry_number,
        "drand_round": product.drand_round,
        "drand_randomness": product.drand_randomness,
        "cast": raffle_crud.get_draw_cast(db, raffle_product_id),
    }
