from datetime import datetime, timedelta, timezone
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from typing import Optional

from app.models.store import StoreProduct
from app.models.raffle import RaffleProduct
from app.models.free_ticket import FreeTicket
from app.models.storage import StorageItem
from app.models.user import User
from app.crud import storage as storage_crud
from app.crud import inventory as inventory_crud


def create_store_product(
    db: Session,
    admin_id: int,
    product_name: str,
    description: Optional[str],
    pay_type: str,
    category: str,
    price: int,
    stock: int,
    image_url: Optional[str],
    inventory_item_id: Optional[int] = None,
    funding_disabled: bool = False,
    sale_mode: str = "regular",
    catalog_item_id: Optional[int] = None,
) -> StoreProduct:
    # 한정 상품은 올리는 수량이 등록 상품의 남은 재고(available) 이하여야 한다 — 품목 행을 잠그고 검사해
    # 화면을 거치지 않은 요청 · 두 곳에서 동시에 게시하는 경우도 막는다. 일반 상품은 개수가 없어 검사 · 묶기 없음.
    # 이벤트 상품(쌀 응모권)은 검사하지 않는다. 재고에서 고른 품목(예전 방식)이면 한정 상품만 연결해 둔다
    inventory_crud.check_catalog_items(db, [catalog_item_id])
    if sale_mode == "limited":
        inventory_crud.check_available(db, [(catalog_item_id or inventory_item_id, stock)], skip_event=True)
    product = StoreProduct(
        admin_id=admin_id,
        product_name=product_name,
        description=description,
        pay_type=pay_type,
        category=category,
        price=price,
        stock=stock,
        image_url=image_url,
        funding_disabled=funding_disabled,
        sale_mode=sale_mode,
        catalog_item_id=catalog_item_id,
    )
    db.add(product)
    db.flush()
    if inventory_item_id is not None and sale_mode == "limited":
        inventory_crud.add_link(db, inventory_item_id, "store", product.store_product_id)
    db.commit()
    db.refresh(product)
    return product


# include_sold_out=False면 응모 상품으로 넘어간 상품만 뺀다 — 응모 전환에 성공해 마지막 재고가 응모 경품이 된 상품(재고 0).
# 상점에서 다 팔려 품절된 상품은 목록에 남겨 SOLD OUT으로 보여준다 (상세에서 구매 버튼 대신 SOLD OUT)
def get_store_products(db: Session, pay_type: Optional[str] = None, include_sold_out: bool = True) -> list[StoreProduct]:
    query = db.query(StoreProduct).filter(StoreProduct.deleted_at.is_(None))
    if pay_type:
        query = query.filter(StoreProduct.pay_type == pay_type)
    if not include_sold_out:
        moved_to_raffle = (
            db.query(RaffleProduct.raffle_product_id)
            .filter(
                RaffleProduct.funding_store_product_id == StoreProduct.store_product_id,
                RaffleProduct.converted_at.isnot(None),
                RaffleProduct.status != "cancelled",   # 응모가 취소되면 재고가 상점으로 돌아온다
            )
            .exists()
        )
        # 재고가 남았거나 일반 상품(개수 없이 판다)이면 그대로, 재고 0이면 응모로 넘어간 게 아닐 때만 (= 상점에서 품절)
        query = query.filter(or_(StoreProduct.stock > 0, StoreProduct.sale_mode == "regular", ~moved_to_raffle))
    return query.order_by(StoreProduct.created_at.desc()).all()


# 응모 전환 모금이 진행 중인 상점 상품 id들 — 상점 목록 카드의 "응모 전환 진행중" 배지용 (쿼리 한 번)
def get_funding_store_product_ids(db: Session, store_product_ids: list[int]) -> set[int]:
    if not store_product_ids:
        return set()
    return {
        pid for (pid,) in db.query(RaffleProduct.funding_store_product_id)
        .filter(
            RaffleProduct.funding_store_product_id.in_(store_product_ids),
            RaffleProduct.status == "funding",
        )
        .distinct()
    }


# 상점 상품별 지금까지 팔린 개수 — 보관함 수량 + 쌀 응모권(쿠폰) 상품 장수. 구매 취소하면 보관함 행이 지워져 빠진다.
# 장부(crud/ledger.py _rounds)의 tickets_sold와 같은 기준
def get_sold_counts(db: Session, store_product_ids: list[int]) -> dict[int, int]:
    if not store_product_ids:
        return {}
    counts: dict[int, int] = {}
    for rows in (
        db.query(StorageItem.store_product_id, func.sum(StorageItem.quantity))
        .filter(StorageItem.store_product_id.in_(store_product_ids))
        .group_by(StorageItem.store_product_id),
        db.query(FreeTicket.store_product_id, func.count(FreeTicket.free_ticket_id))
        .filter(FreeTicket.store_product_id.in_(store_product_ids))
        .group_by(FreeTicket.store_product_id),
    ):
        for store_product_id, n in rows:
            counts[store_product_id] = counts.get(store_product_id, 0) + int(n or 0)
    return counts


# include_deleted=True: 이미 결제된 주문의 응답을 다시 만들 때처럼, 삭제된 상품도 찾아야 하는 경우
def get_store_product(db: Session, store_product_id: int, include_deleted: bool = False) -> Optional[StoreProduct]:
    query = db.query(StoreProduct).filter(StoreProduct.store_product_id == store_product_id)
    if not include_deleted:
        query = query.filter(StoreProduct.deleted_at.is_(None))
    return query.first()


# 재고 차감 시 동시 구매로 재고가 음수가 되지 않도록 행 잠금으로 조회
def get_store_product_for_update(db: Session, store_product_id: int) -> Optional[StoreProduct]:
    return (
        db.query(StoreProduct)
        .filter(StoreProduct.store_product_id == store_product_id)
        .with_for_update()
        .first()
    )


class StorePurchaseError(Exception):
    pass


class StoreUpdateError(Exception):
    pass


# 게시 상품 정보 고치기 — changes에 들어 있는 칸만 바꾼다 (commit은 호출한 쪽에서, 상품 행은 잠가서 넘긴다).
# 가격: 응모 전환 모금이 진행 중이면 막는다 (모금 응모권 수 · 전환 기준이 상점 가격으로 정해져 있다).
# 이미 결제 창을 연 주문은 결제 금액이 새 가격과 달라 지급 단계에서 자동 환불된다 (crud/payment.py)
def update_store_product_info(db: Session, product: StoreProduct, changes: dict) -> None:
    from app.schemas.store import STORE_CATEGORIES   # schemas → crud 순환 import 피하기
    if "product_name" in changes:
        name = (changes["product_name"] or "").strip()
        if not name:
            raise StoreUpdateError("상품명을 입력해주세요")
        product.product_name = name[:200]
    if "description" in changes:
        product.description = (changes["description"] or "").strip() or None
    if "category" in changes:
        category = changes["category"]
        if category is None or category not in STORE_CATEGORIES[product.pay_type]:
            raise StoreUpdateError("해당 상점에서 사용할 수 없는 분류입니다")
        product.category = category
    if "price" in changes and changes["price"] != product.price:
        price = changes["price"]
        if price is None or price <= 0:
            raise StoreUpdateError("가격은 0보다 커야 합니다")
        if get_funding_store_product_ids(db, [product.store_product_id]):
            raise StoreUpdateError("응모 전환 모금이 진행 중이라 가격을 바꿀 수 없어요. 모금이 끝난 뒤 바꿔 주세요")
        product.price = price


# 쌀포인트 상점의 쿠폰(쌀 응모권) — 사면 보관함에 쌀 응모권이 바로 들어간다 (배송 상품이 아니다)
# 계정당 한 주(한국 시간 월요일 0시 ~ 다음 월요일 0시)에 이 장수까지만 살 수 있다
TICKET_CATEGORY = "coupon"
TICKET_WEEKLY_LIMIT = 2
_KST = timedelta(hours=9)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# 이번 주 시작 시각(한국 시간 월요일 0시)을 UTC로
def _week_start_utc(now: datetime) -> datetime:
    kst = now + _KST
    monday = (kst - timedelta(days=kst.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return monday - _KST


# 한정 상품만 개수가 있다 — 일반(regular) 상품은 재고 확인·차감·복구를 하지 않는다
def is_limited(product: StoreProduct) -> bool:
    return product.sale_mode != "regular"


def is_ticket_product(product: StoreProduct) -> bool:
    return product.pay_type == "ssal" and product.category == TICKET_CATEGORY


# 이번 주에 상점에서 산 쌀 응모권 장수 (쓴 것 포함)
def tickets_bought_this_week(db: Session, user_id: int) -> int:
    return (
        db.query(func.count(FreeTicket.free_ticket_id))
        .filter(
            FreeTicket.user_id == user_id,
            FreeTicket.kind == "store_purchase",
            FreeTicket.created_at >= _week_start_utc(_utcnow()),
        )
        .scalar()
    ) or 0


# 쌀 응모권 구매 — 주간 한도 확인, 재고 차감, 쌀 응모권 지급 (commit은 호출한 쪽에서)
# 같은 사람이 동시에 사도 한도를 넘지 않게 회원 행을 잠그고 센다. 지급한 응모권 목록을 돌려준다
def fulfill_ticket_purchase(db: Session, store_product_id: int, user_id: int, quantity: int):
    if quantity <= 0:
        raise StorePurchaseError("구매 수량은 1개 이상이어야 합니다")
    db.query(User.user_id).filter(User.user_id == user_id).with_for_update().first()
    product = get_store_product_for_update(db, store_product_id)
    if not product or product.deleted_at is not None:
        raise StorePurchaseError("상품을 찾을 수 없습니다")
    if not is_ticket_product(product):
        raise StorePurchaseError("쌀 응모권 상품이 아닙니다")
    bought = tickets_bought_this_week(db, user_id)
    if bought + quantity > TICKET_WEEKLY_LIMIT:
        left = max(TICKET_WEEKLY_LIMIT - bought, 0)
        raise StorePurchaseError(
            f"쌀 응모권은 한 주에 {TICKET_WEEKLY_LIMIT}장까지 살 수 있어요"
            + (f" (이번 주 {left}장 더 살 수 있어요)" if left else ". 다음 주 월요일에 다시 살 수 있어요")
        )
    if is_limited(product):
        if product.stock < quantity:
            raise StorePurchaseError("재고가 부족합니다")
        product.stock -= quantity
    now = _utcnow()
    tickets = [
        FreeTicket(user_id=user_id, kind="store_purchase", store_product_id=product.store_product_id, created_at=now)
        for _ in range(quantity)
    ]
    db.add_all(tickets)
    db.flush()
    return product, tickets


# 상점 구매 — 재고 차감과 보관함 적재 (commit은 호출한 쪽에서). 재고 부족이면 StorePurchaseError
def fulfill_store_purchase(
    db: Session, store_product_id: int, user_id: int, quantity: int, pay_type: str, payment_id: Optional[str] = None,
):
    if quantity <= 0:
        raise StorePurchaseError("구매 수량은 1개 이상이어야 합니다")
    product = get_store_product_for_update(db, store_product_id)
    if not product:
        raise StorePurchaseError("상품을 찾을 수 없습니다")
    if product.pay_type != pay_type:
        raise StorePurchaseError("결제 방식이 맞지 않는 상품입니다")
    # 일반 상품은 재고를 확인·차감하지 않는다 (모자라면 운영자가 떼 와서 보낸다)
    if is_limited(product):
        if product.stock < quantity:
            raise StorePurchaseError("재고가 부족합니다")
        product.stock -= quantity
        # 응모 전환 모금 중에 마지막 재고가 팔리면 모금을 취소·환불한다 (경품으로 줄 물건이 없어짐)
        if product.stock == 0:
            from app.crud import raffle as raffle_crud   # raffle → store 순환 import를 피해 여기서
            raffle_crud.cancel_funding_on_store_sellout(db, product.store_product_id)
    item = storage_crud.add_store_purchase(
        db,
        user_id=user_id,
        store_product_id=product.store_product_id,
        quantity=quantity,
        amount_spent=product.price * quantity,
        payment_id=payment_id,
    )
    return product, item
