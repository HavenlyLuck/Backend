# app/routers/store.py
from fastapi import APIRouter, Depends, Form, File, UploadFile, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional, Literal
from datetime import datetime, timezone

from app.database import get_db
from app.core.dependencies import get_current_admin, get_current_user, get_optional_user, has_admin_access
from app.models.user import User
from app.schemas.store import (
    STORE_CATEGORIES, StoreCategory, StoreProductResponse, StoreProductDetailResponse,
    StorePurchaseRequest, StorePurchaseResponse, StoreStockUpdate, StoreProductInfoUpdate,
)
from app.schemas.raffle import RaffleEntryCreateResponse, FreeTicketEntryRequest
from app.services.cloudinary import upload_image
from app.crud import store as store_crud
from app.crud import point as point_crud
from app.crud import inventory as inventory_crud
from app.crud import raffle as raffle_crud
from app.crud import gallery as gallery_crud
from app.schemas.gallery import GalleryOrderRequest

router = APIRouter()

# 상점 상품 등록 (관리자 전용) — 결제 상점(cash)/쌀포인트 상점(ssal) 중 하나를 지정해서 등록
@router.post("", response_model=StoreProductResponse)
def create_store_product(
    product_name: str = Form(...),
    description: Optional[str] = Form(None),
    pay_type: Literal["cash", "ssal"] = Form(...),
    category: StoreCategory = Form(...),
    price: int = Form(...),
    stock: int = Form(...),
    image: Optional[UploadFile] = File(None),
    inventory_item_id: Optional[int] = Form(None),
    funding_disabled: bool = Form(False),
    # limited(한정): 올린 개수(stock)만큼 팔고 다 팔리면 매진 / regular(일반): 개수 없이 계속 판매 (stock 0)
    # 프론트 규칙 — 결제 상점 전부 · 쌀포인트 상점 goods는 한정, 쌀포인트 상점 avatar · coupon은 일반
    sale_mode: Literal["limited", "regular"] = Form("regular"),
    catalog_item_id: Optional[int] = Form(None),                   # 등록 상품 연결 — 한정 상품이면 남은 재고 이하로만 올릴 수 있다
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    if price <= 0:
        raise HTTPException(status_code=400, detail="가격은 0보다 커야 합니다")
    if stock < 0:
        raise HTTPException(status_code=400, detail="재고는 0 이상이어야 합니다")
    if sale_mode == "limited" and stock < 1:
        raise HTTPException(status_code=400, detail="한정 상품은 판매 수량을 1개 이상 입력해주세요")
    if category not in STORE_CATEGORIES[pay_type]:
        raise HTTPException(status_code=400, detail="해당 상점에서 사용할 수 없는 분류입니다")

    image_url = upload_image(image, folder="store_products") if image else None
    try:
        return store_crud.create_store_product(
            db,
            admin_id=admin.user_id,
            product_name=product_name,
            description=description,
            pay_type=pay_type,
            category=category,
            price=price,
            stock=stock if sale_mode == "limited" else 0,   # 일반 상품은 개수가 없다
            image_url=image_url,
            inventory_item_id=inventory_item_id,
            funding_disabled=funding_disabled and pay_type == "cash",
            sale_mode=sale_mode,
            catalog_item_id=catalog_item_id,
        )
    except inventory_crud.InventoryError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


# 상점 판매 수량 조정 (관리자) — 0 = 판매 종료. 한정 상품을 늘리면 늘린 만큼 등록 상품의 남은 재고가 있어야 한다
@router.patch("/{store_product_id}", response_model=StoreProductResponse)
def update_store_product_stock(
    store_product_id: int,
    payload: StoreStockUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    if payload.stock < 0:
        raise HTTPException(status_code=400, detail="수량은 0 이상이어야 합니다")
    product = store_crud.get_store_product_for_update(db, store_product_id)
    if not product:
        db.rollback()
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    try:
        inventory_crud.check_store_stock_increase(db, product, payload.stock)   # 수량을 바꾸기 전에 검사
    except inventory_crud.InventoryError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    product.stock = payload.stock
    db.commit()
    db.refresh(product)
    return product


# 게시 상품 정보 고치기 (관리자) — 보내지 않은 칸은 그대로. 응모 전환 모금이 진행 중이면 가격은 못 바꾼다
@router.patch("/{store_product_id}/info", response_model=StoreProductResponse)
def update_store_product_info(
    store_product_id: int,
    payload: StoreProductInfoUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    product = store_crud.get_store_product_for_update(db, store_product_id)
    if not product or product.deleted_at is not None:
        db.rollback()
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    try:
        store_crud.update_store_product_info(db, product, payload.model_dump(exclude_unset=True))
    except store_crud.StoreUpdateError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    db.commit()
    db.refresh(product)
    return StoreProductResponse.model_validate(product).model_copy(update={
        "funding_active": product.store_product_id in store_crud.get_funding_store_product_ids(db, [product.store_product_id]),
    })


# 품절 상품 삭제 (관리자) — 구매 내역(보관함)이 상품을 참조하므로 행은 남기고 목록·상세에서 숨긴다
@router.delete("/{store_product_id}", status_code=204)
def delete_store_product(
    store_product_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    product = store_crud.get_store_product_for_update(db, store_product_id)
    if not product or product.deleted_at is not None:
        db.rollback()
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    if product.stock > 0:
        db.rollback()
        raise HTTPException(status_code=400, detail="품절된 상품만 삭제할 수 있습니다. 먼저 판매 종료해 주세요")
    product.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()


# 상점 상품 목록 조회
@router.get("", response_model=list[StoreProductResponse])
def list_store_products(
    pay_type: Optional[Literal["cash", "ssal"]] = Query(None),
    # 기본은 품절 상품을 숨긴다. 관리자 화면·상품 상세처럼 품절 상품도 필요하면 true
    include_sold_out: bool = Query(False),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_optional_user),
):
    products = store_crud.get_store_products(db, pay_type=pay_type, include_sold_out=include_sold_out)
    ids = [p.store_product_id for p in products]
    # 응모 전환 모금 중인 상품 — 카드에 "응모 전환 진행중" 배지
    funding = store_crud.get_funding_store_product_ids(db, ids)
    # 관리자(OTP 인증)에게는 상품마다 팔린 개수를 함께 준다 — 상품 게시 "N개 판매" · 안 팔리고 끝난 상품 구분용
    sold = store_crud.get_sold_counts(db, ids) if has_admin_access(viewer) else None
    return [
        StoreProductResponse.model_validate(p).model_copy(update={
            "funding_active": p.store_product_id in funding,
            **({"sold_count": sold.get(p.store_product_id, 0)} if sold is not None else {}),
        })
        for p in products
    ]


# 상점 상품 상세 조회
@router.get("/{store_product_id}", response_model=StoreProductDetailResponse)
def get_store_product(
    store_product_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_optional_user),
):
    product = store_crud.get_store_product(db, store_product_id)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    response = StoreProductDetailResponse.model_validate(product)
    # 결제 상점 상품은 응모 전환 모금 현황을 함께 내려준다 (응모 전환을 막은 상품은 내려주지 않아 칸이 안 보인다)
    if product.pay_type == "cash" and not product.funding_disabled:
        response.funding = raffle_crud.get_funding_status(db, product, viewer)
    if store_crud.is_ticket_product(product):
        response.weekly_limit = store_crud.TICKET_WEEKLY_LIMIT
        if viewer:
            response.bought_this_week = store_crud.tickets_bought_this_week(db, viewer.user_id)
    return response


# ── 사진 관리 (관리자) — 대표 사진 바꾸기, 상세 사진 올리기 · 순서 바꾸기 · 빼기 (app/crud/gallery.py)
def _store_for_edit(db: Session, store_product_id: int):
    product = store_crud.get_store_product(db, store_product_id)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    return product


@router.put("/{store_product_id}/image", response_model=StoreProductResponse)
def replace_store_image(store_product_id: int, image: UploadFile = File(...), db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    product = _store_for_edit(db, store_product_id)
    gallery_crud.replace_main_image(product, image, folder="store_products")
    db.commit()
    db.refresh(product)
    return product


@router.post("/{store_product_id}/gallery", response_model=StoreProductResponse)
def add_store_gallery(store_product_id: int, images: list[UploadFile] = File(...), db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    product = _store_for_edit(db, store_product_id)
    gallery_crud.add_images(product, images, folder="store_products")
    db.commit()
    db.refresh(product)
    return product


@router.put("/{store_product_id}/gallery", response_model=StoreProductResponse)
def set_store_gallery(store_product_id: int, body: GalleryOrderRequest, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    product = _store_for_edit(db, store_product_id)
    gallery_crud.set_order(product, body.urls)
    db.commit()
    db.refresh(product)
    return product


# 보관함 쌀 응모권으로 응모 전환 모금에 참여 — 결제 없이 응모권을 이 상품의 모금 응모권으로 쓴다.
# 진행 중인 모금이 없으면 새로 열고, 이번 응모로 1/3을 넘으면 응모 상품으로 전환된다
@router.post("/{store_product_id}/funding/free", response_model=RaffleEntryCreateResponse)
def fund_with_free_tickets(
    store_product_id: int,
    body: FreeTicketEntryRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        entry = raffle_crud.fund_with_free_tickets(db, store_product_id, user.user_id, body.ticket_count)
    except raffle_crud.RaffleEntryError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    entry.total_ticket_count = raffle_crud.get_user_total_ticket_count(db, entry.raffle_product_id, user.user_id)
    return entry


# 쌀포인트 상점 구매 — 쌀포인트 차감, 재고 차감, 보관함 적재를 한 트랜잭션으로 처리
# (결제 상점 상품은 /payments 에서 카드 결제 후 지급한다)
@router.post("/{store_product_id}/purchase", response_model=StorePurchaseResponse)
def purchase_store_product(
    store_product_id: int,
    payload: StorePurchaseRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    product = store_crud.get_store_product(db, store_product_id)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    if product.pay_type != "ssal":
        raise HTTPException(status_code=400, detail="카드 결제로 구매하는 상품입니다")

    # 쌀 응모권(쿠폰) — 보관함 상품 대신 쌀 응모권을 바로 넣는다 (한 주 한도 있음)
    if store_crud.is_ticket_product(product):
        try:
            product, tickets = store_crud.fulfill_ticket_purchase(db, store_product_id, user.user_id, payload.quantity)
            point_crud.apply_point_change(
                db,
                user_id=user.user_id,
                amount=-product.price * payload.quantity,
                reason="store_purchase",
                reference_id=tickets[0].free_ticket_id,
                description=f"{product.product_name} 구매 ({payload.quantity}장)",
            )
        except (store_crud.StorePurchaseError, ValueError) as e:
            db.rollback()
            raise HTTPException(status_code=400, detail=str(e))
        db.commit()
        return {
            "storage_item_id": None,
            "store_product_id": product.store_product_id,
            "quantity": payload.quantity,
            "amount_spent": product.price * payload.quantity,
            "pay_type": product.pay_type,
            "remaining_stock": product.stock,
            "free_tickets": len(tickets),
        }

    try:
        product, item = store_crud.fulfill_store_purchase(db, store_product_id, user.user_id, payload.quantity, "ssal")
        point_crud.apply_point_change(
            db,
            user_id=user.user_id,
            amount=-item.amount_spent,
            reason="store_purchase",
            reference_id=item.storage_item_id,
            description=f"{product.product_name} 구매 ({payload.quantity}개)",
        )
    except (store_crud.StorePurchaseError, ValueError) as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    db.commit()
    return store_purchase_response(product, item)


def store_purchase_response(product, item) -> dict:
    return {
        "storage_item_id": item.storage_item_id,
        "store_product_id": product.store_product_id,
        "quantity": item.quantity,
        "amount_spent": item.amount_spent,
        "pay_type": product.pay_type,
        "remaining_stock": product.stock,
    }
