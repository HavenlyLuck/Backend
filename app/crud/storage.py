import logging
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from app.models.storage import StorageItem
from app.models.raffle import RaffleProduct, RaffleEntry
from app.models.store import StoreProduct
from app.models.kuji import KujiSet, KujiPrize
from app.models.payment import Payment
from app.models.user import User
from app.models.address import ShippingAddress
from app.models.free_ticket import FreeTicket
from app.crud import point as point_crud
from app.crud import address as address_crud
from app.crud import alimtalk as alimtalk_crud


class StorageCancelError(Exception):
    pass


# 배송 신청할 수 없는 경우 (보관함에 없음 · 이미 신청됨 · 배송지 없음)
class ShippingRequestError(Exception):
    pass


# 보관 기한 — 응모 당첨·쿠지 상품은 보관함에 들어온 날부터 이 기간 안에 배송 신청하지 않으면 쌀 응모권으로 바뀐다.
# 상점에서 산 상품은 대상이 아니다. 프론트 lib/storageExpiry.ts와 값이 같아야 한다
STORAGE_KEEP_DAYS = 30
CONVERT_WON_PER_TICKET = 2000   # 상품 가치 2,000원당 쌀 응모권 1장
KUJI_COST_MARKUP_PERCENT = 130  # 쿠지 상품은 정가가 없어 원가 × 1.3을 가치로 본다
CONVERT_BATCH = 100


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


# 바뀔 쌀 응모권 장수 — 응모: 정가 ÷ 2,000원(올림), 쿠지 상 · 라스트원상: 원가 × 1.3 ÷ 2,000원(올림, 1개당) × 개수.
# 원가는 등록 상품의 매입 평균 단가(없으면 쿠지 등록 때 적은 원가). 값을 알 수 없어도 최소 1장은 준다
def convert_tickets(item: StorageItem, raffle: Optional[RaffleProduct], kuji: Optional[KujiSet],
                    prize: Optional[KujiPrize], costs: dict[int, int], links: dict) -> Optional[int]:
    if item.source == "raffle":
        price = raffle.price_krw if raffle else 0
        return max(1, _ceil_div(price, CONVERT_WON_PER_TICKET))
    if item.source != "kuji":
        return None
    if prize is not None:
        catalog = prize.catalog_item_id or links.get(("kuji_prize", prize.kuji_prize_id))
        cost = costs.get(catalog) or prize.cost or 0
    else:
        catalog = (kuji.last_one_catalog_item_id if kuji else None) or (links.get(("kuji_last_one", kuji.kuji_set_id)) if kuji else None)
        cost = costs.get(catalog) or (kuji.last_one_cost if kuji else 0) or 0
    per_unit = max(1, _ceil_div(cost * KUJI_COST_MARKUP_PERCENT, 100 * CONVERT_WON_PER_TICKET))
    return per_unit * item.quantity


# 쿠지 상품의 원가 계산에 필요한 등록 상품 평균 단가 · 예전 재고 연결
def _kuji_cost_info(db: Session, kujis, prizes) -> tuple[dict[int, int], dict]:
    from app.crud import inventory as inventory_crud   # 순환 import 피하기
    links = inventory_crud.get_link_map(db)
    ids = [p.catalog_item_id or links.get(("kuji_prize", p.kuji_prize_id)) for p in prizes if p]
    ids += [k.last_one_catalog_item_id or links.get(("kuji_last_one", k.kuji_set_id)) for k in kujis if k]
    return inventory_crud.get_purchase_avg_costs(db, ids), links


# 추첨 결과 저장과 같은 트랜잭션에서 호출한다 (commit은 호출한 쪽에서)
def add_raffle_win(db: Session, user_id: int, raffle_product_id: int) -> StorageItem:
    item = StorageItem(
        user_id=user_id,
        source="raffle",
        raffle_product_id=raffle_product_id,
        quantity=1,
    )
    db.add(item)
    db.flush()
    return item


# 상점 구매와 같은 트랜잭션에서 호출한다 (commit은 호출한 쪽에서)
def add_store_purchase(
    db: Session, user_id: int, store_product_id: int, quantity: int, amount_spent: int, payment_id: Optional[str] = None,
) -> StorageItem:
    item = StorageItem(
        user_id=user_id,
        source="store",
        store_product_id=store_product_id,
        quantity=quantity,
        amount_spent=amount_spent,
        payment_id=payment_id,
    )
    db.add(item)
    db.flush()
    return item


# 쿠지 뽑기와 같은 트랜잭션에서 호출한다 (commit은 호출한 쪽에서)
# 라스트원상은 kuji_prize_id 없이 kuji_set_id만 남긴다
def add_kuji_win(
    db: Session, user_id: int, kuji_set_id: int, kuji_prize_id: Optional[int], quantity: int, amount_spent: Optional[int],
    payment_id: Optional[str] = None,
) -> StorageItem:
    item = StorageItem(
        user_id=user_id,
        source="kuji",
        kuji_set_id=kuji_set_id,
        kuji_prize_id=kuji_prize_id,
        quantity=quantity,
        amount_spent=amount_spent,
        payment_id=payment_id,
    )
    db.add(item)
    db.flush()
    return item


def _kuji_item_name(kuji: Optional[KujiSet], prize: Optional[KujiPrize]) -> tuple[str, Optional[str]]:
    if not kuji:
        return "(삭제된 상품)", None
    if prize:
        return f"{kuji.title} {prize.grade}상 - {prize.name}", prize.image_url or kuji.image_url
    return f"{kuji.title} 라스트원상 - {kuji.last_one_name}", kuji.last_one_image_url or kuji.image_url


def _storage_query(db: Session, *extra):
    return (
        db.query(StorageItem, RaffleProduct, StoreProduct, KujiSet, KujiPrize, *extra)
        .outerjoin(RaffleProduct, StorageItem.raffle_product_id == RaffleProduct.raffle_product_id)
        .outerjoin(StoreProduct, StorageItem.store_product_id == StoreProduct.store_product_id)
        .outerjoin(KujiSet, StorageItem.kuji_set_id == KujiSet.kuji_set_id)
        .outerjoin(KujiPrize, StorageItem.kuji_prize_id == KujiPrize.kuji_prize_id)
    )


# 보관함 상품 1건 — 당첨/구매 상품 정보를 붙인다
def _item_dict(item, raffle, store, kuji, prize) -> dict:
    product = raffle or store
    if item.source == "kuji":
        name, image_url = _kuji_item_name(kuji, prize)
    elif item.source == "lightning":
        name, image_url = f"번개 피하기 - {item.prize_name or '상품'}", item.prize_image_url
    elif item.source == "idea_contest":
        name, image_url = f"아이디어 공모전 - {item.prize_name or '상품'}", item.prize_image_url
    elif item.source == "fishing":
        name, image_url = f"구름 낚시 - {item.prize_name or '상품'}", item.prize_image_url
    else:
        name = product.product_name if product else "(삭제된 상품)"
        image_url = product.image_url if product else None
    return {
        "storage_item_id": item.storage_item_id,
        "source": item.source,
        "raffle_product_id": item.raffle_product_id,
        "store_product_id": item.store_product_id,
        "kuji_set_id": item.kuji_set_id,
        "kuji_prize_id": item.kuji_prize_id,
        "product_name": name,
        "image_url": image_url,
        "quantity": item.quantity,
        "price_krw": raffle.price_krw if raffle else None,
        "pay_type": store.pay_type if store else ("cash" if item.source == "kuji" and item.amount_spent else None),
        "amount_spent": item.amount_spent,
        "status": item.status,
        "address_id": item.address_id,
        "shipping_payment_id": item.shipping_payment_id,
        "requested_at": item.requested_at,
        "created_at": item.created_at,
        "carrier": item.carrier,
        "tracking_number": item.tracking_number,
        "shipped_at": item.shipped_at,
        "delivered_at": item.delivered_at,
    }


# 내 보관함 — 최신순.
# 응모 당첨 상품은 당첨자가 추첨 결과를 확인한 뒤(raffle_entries.result_checked_at)부터 보여준다 —
# 결과 화면보다 보관함에서 먼저 당첨을 알게 되지 않게
def get_user_storage_items(db: Session, user_id: int) -> list[dict]:
    result_checked = (
        db.query(RaffleEntry.entry_id)
        .filter(
            RaffleEntry.raffle_product_id == StorageItem.raffle_product_id,
            RaffleEntry.user_id == user_id,
            RaffleEntry.result_checked_at.isnot(None),
        )
        .exists()
    )
    rows = (
        _storage_query(db)
        .filter(StorageItem.user_id == user_id, StorageItem.status.notin_(["converted", "reclaimed"]))
        .filter(or_(StorageItem.source != "raffle", result_checked))
        .order_by(StorageItem.created_at.desc(), StorageItem.storage_item_id.desc())
        .all()
    )
    kuji_rows = [r for r in rows if r[0].source == "kuji"]
    costs, links = _kuji_cost_info(db, [r[3] for r in kuji_rows], [r[4] for r in kuji_rows]) if kuji_rows else ({}, {})
    return [
        {**_item_dict(*row), "convert_tickets": convert_tickets(row[0], row[1], row[3], row[4], costs, links)}
        for row in rows
    ]


# 관리자 배송 관리 — 배송 신청(requested) / 발송 완료(shipped)된 상품 + 신청한 사람 · 배송지.
# 배송지는 고객이 나중에 지웠어도(deleted_at) 신청 당시 주소로 보내야 하므로 그대로 붙인다
def get_admin_shipping_items(db: Session, status: str) -> list[dict]:
    return _admin_items(db, StorageItem.status == status)


# 관리자 배송완료 처리 전 확인용 — 고른 보관함 상품의 받는 사람 · 배송지 · 송장 (상태 상관없이)
def get_admin_items_by_ids(db: Session, storage_item_ids: list[int]) -> list[dict]:
    return _admin_items(db, StorageItem.storage_item_id.in_(storage_item_ids))


def _admin_items(db: Session, condition) -> list[dict]:
    rows = (
        _storage_query(db, User, ShippingAddress)
        .join(User, StorageItem.user_id == User.user_id)
        .outerjoin(ShippingAddress, StorageItem.address_id == ShippingAddress.address_id)
        .filter(condition)
        .order_by(StorageItem.requested_at.asc(), StorageItem.storage_item_id.asc())
        .all()
    )
    result = []
    for item, raffle, store, kuji, prize, user, addr in rows:
        data = _item_dict(item, raffle, store, kuji, prize)
        data["user_id"] = user.user_id
        data["nickname"] = user.nickname
        data["address"] = {
            "recipient": addr.recipient,
            "phone": addr.phone,
            "zip_code": addr.zip_code,
            "address1": addr.address1,
            "address2": addr.address2,
        } if addr else None
        result.append(data)
    return result


def get_items_for_update(db: Session, storage_item_ids: list[int]) -> list[StorageItem]:
    return (
        db.query(StorageItem)
        .filter(StorageItem.storage_item_id.in_(storage_item_ids))
        .with_for_update()
        .all()
    )


# 택배 없이 직접 건네준 경우 — 송장번호 없이 받고, 배송 출발 알림톡 · 배송 조회 없이 바로 배송 완료.
# 프론트(lib/shipping.ts)와 같은 값. 송장 칸에는 "-"를 넣어 둔다 (화면이 송장 칸이 있어야 "직접 전달"로 묶어 보여준다)
DIRECT_HANDOFF = "직접 전달"
DIRECT_HANDOFF_TRACKING = "-"


def mark_shipped(db: Session, items: list[StorageItem], carrier: str, tracking_number: str) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    direct = carrier == DIRECT_HANDOFF
    for item in items:
        item.status = "shipped"
        item.carrier = carrier
        item.tracking_number = (tracking_number or DIRECT_HANDOFF_TRACKING) if direct else tracking_number
        item.shipped_at = now
        if direct:
            item.delivered_at = now
    if direct:
        db.commit()
        return
    # 받는 회원마다 택배 발송 알림톡 (보통 한 박스 = 한 회원)
    names = {
        row[0].storage_item_id: _item_dict(*row)["product_name"]
        for row in _storage_query(db).filter(StorageItem.storage_item_id.in_([i.storage_item_id for i in items]))
    }
    by_user: dict[int, list[StorageItem]] = {}
    for item in sorted(items, key=lambda i: i.storage_item_id):
        by_user.setdefault(item.user_id, []).append(item)
    for user_id, user_items in by_user.items():
        alimtalk_crud.enqueue_shipped(
            db, user_id, user_items[0].storage_item_id,
            [names.get(i.storage_item_id, "주문 상품") for i in user_items], carrier, tracking_number,
        )
    db.commit()


def get_user_items_for_update(db: Session, user_id: int, storage_item_ids: list[int]) -> list[StorageItem]:
    return (
        db.query(StorageItem)
        .filter(StorageItem.user_id == user_id, StorageItem.storage_item_id.in_(storage_item_ids))
        .with_for_update()
        .all()
    )


# 배송 신청할 수 있는지 확인 — 보관 중(ready)인 내 상품 + 내 배송지. 확인한 상품들을 잠근 채로 돌려준다
def _check_shipping(db: Session, user_id: int, storage_item_ids: list[int], address_id: int) -> list[StorageItem]:
    ids = set(storage_item_ids)
    if not ids:
        raise ShippingRequestError("배송 신청할 상품을 선택해주세요")
    if not address_crud.get_user_address(db, user_id, address_id):
        raise LookupError("배송지를 찾을 수 없습니다")
    items = get_user_items_for_update(db, user_id, list(ids))
    if len(items) != len(ids):
        raise LookupError("보관함에 없는 상품이 포함되어 있습니다")
    if any(item.status != "ready" for item in items):
        raise ShippingRequestError("이미 배송 신청된 상품이 포함되어 있습니다")
    return items


# 배송비 결제창을 열기 전 확인 (결제 후 fulfill_shipping에서 다시 확인한다)
def check_can_request_shipping(db: Session, user_id: int, storage_item_ids: list[int], address_id: int) -> int:
    try:
        return len(_check_shipping(db, user_id, storage_item_ids, address_id))
    finally:
        db.rollback()   # 확인만 하고 잠금을 푼다


# 배송비 결제 확인 후 배송 신청 접수 — 결제 완료 처리와 같은 트랜잭션에서 호출한다 (commit은 호출한 쪽에서).
# 그 사이 다른 결제로 이미 신청됐거나 배송지를 지웠으면 ShippingRequestError/LookupError → 결제를 환불한다
def fulfill_shipping(db: Session, user_id: int, storage_item_ids: list[int], address_id: int, payment_id: str) -> list[StorageItem]:
    items = _check_shipping(db, user_id, storage_item_ids, address_id)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for item in items:
        item.status = "requested"
        item.address_id = address_id
        item.requested_at = now
        item.shipping_payment_id = payment_id
    db.flush()
    names = {
        row[0].storage_item_id: _item_dict(*row)["product_name"]
        for row in _storage_query(db).filter(StorageItem.storage_item_id.in_([i.storage_item_id for i in items]))
    }
    alimtalk_crud.enqueue_shipping_requested(
        db, user_id, payment_id,
        [names.get(i.storage_item_id) or "주문 상품" for i in sorted(items, key=lambda i: i.storage_item_id)], now,
    )
    return items


# 배송 신청 취소 — 발송 전(requested)에만. 같은 배송비로 같이 신청한 상품은 한 박스라 함께 취소되고 보관 중으로 돌아간다.
# 배송비 결제는 cancel_requested로 바꿔 둔다. commit 후 호출한 쪽이 포트원 환불을 요청한다 (실패하면 주기 작업이 다시 시도)
# 반환: 환불 요청할 payment_id (배송비 없이 신청됐던 예전 신청이면 None)
def cancel_shipping(db: Session, user_id: int, storage_item_id: int) -> Optional[str]:
    item = (
        db.query(StorageItem)
        .filter(StorageItem.storage_item_id == storage_item_id, StorageItem.user_id == user_id)
        .with_for_update()
        .first()
    )
    if not item:
        raise LookupError("보관함에 없는 상품입니다")
    if item.status == "shipped":
        raise StorageCancelError("이미 발송된 상품은 배송 신청을 취소할 수 없습니다")
    if item.status != "requested":
        raise StorageCancelError("배송 신청한 상품이 아닙니다")

    payment = None
    items = [item]
    if item.shipping_payment_id:
        payment = (
            db.query(Payment)
            .filter(Payment.payment_id == item.shipping_payment_id, Payment.user_id == user_id)
            .with_for_update()
            .first()
        )
        if not payment or payment.status != "paid":
            raise StorageCancelError("환불할 수 없는 배송비 결제입니다. 고객센터로 문의해주세요")
        items = (
            db.query(StorageItem)
            .filter(StorageItem.shipping_payment_id == payment.payment_id)
            .with_for_update()
            .all()
        )
        # 관리자가 일부만 먼저 발송했으면 배송비를 돌려줄 수 없다
        if any(i.status != "requested" for i in items):
            raise StorageCancelError("함께 신청한 상품 중 이미 발송된 상품이 있어 취소할 수 없습니다. 고객센터로 문의해주세요")
        payment.status = "cancel_requested"
        payment.cancel_reason = "배송 신청 취소"

    for i in items:
        i.status = "ready"
        i.address_id = None
        i.requested_at = None
        i.shipping_payment_id = None
    db.commit()
    return payment.payment_id if payment else None


# 보관함에서 상점 구매 취소 — 배송 신청 전(ready)인 카드 결제 상점 구매만 가능 (쌀포인트 구매는 취소 불가).
# 재고를 되돌리고 보관함에서 빼고, 결제는 cancel_requested로 바꿔 둔다.
# commit 후 호출한 쪽이 포트원 환불을 요청한다 (실패하면 주기 작업이 다시 시도)
# 반환: 환불 요청할 payment_id
def cancel_store_purchase(db: Session, user_id: int, storage_item_id: int) -> str:
    item = (
        db.query(StorageItem)
        .filter(StorageItem.storage_item_id == storage_item_id, StorageItem.user_id == user_id)
        .with_for_update()
        .first()
    )
    if not item:
        raise LookupError("보관함에 없는 상품입니다")
    if item.source != "store":
        raise StorageCancelError("상점에서 구매한 상품만 구매 취소할 수 있습니다")
    if item.status != "ready":
        raise StorageCancelError("배송 신청한 상품은 구매 취소할 수 없습니다")

    product = (
        db.query(StoreProduct)
        .filter(StoreProduct.store_product_id == item.store_product_id)
        .with_for_update()
        .first()
    )
    if not product:
        raise StorageCancelError("구매 취소할 수 없는 상품입니다")
    if product.pay_type != "cash":
        raise StorageCancelError("쌀포인트로 구매한 상품은 구매 취소할 수 없습니다")

    payment = (
        db.query(Payment).filter(Payment.payment_id == item.payment_id).with_for_update().first()
        if item.payment_id else None
    )
    if not payment or payment.status != "paid":
        raise StorageCancelError("구매 취소할 수 없는 결제입니다")
    payment.status = "cancel_requested"
    payment.cancel_reason = "보관함에서 구매 취소"
    if payment.point_used:
        # 할인에 쓴 쌀포인트는 카드 환불과 함께 바로 돌려준다
        point_crud.apply_point_change(
            db, user_id, payment.point_used, "store_discount_refund",
            reference_id=item.storage_item_id,
            description=f"{product.product_name} 구매 취소 — 할인 쌀포인트 반환"[:255],
        )

    if product.sale_mode != "regular":   # 일반 상품은 개수가 없어 되돌리지 않는다
        product.stock += item.quantity
    db.delete(item)
    db.commit()
    return payment.payment_id


# 이 사람이 이 송장으로 받은 상품 (배송 조회 권한 확인용)
def get_user_items_by_tracking(db: Session, user_id: int, carrier: str, tracking_number: str) -> list[StorageItem]:
    return (
        db.query(StorageItem)
        .filter(
            StorageItem.user_id == user_id,
            StorageItem.status == "shipped",
            StorageItem.carrier == carrier,
            StorageItem.tracking_number == tracking_number,
        )
        .all()
    )


# 관리자 배송완료 처리 — 배송 신청 없이도(보관 중) 바로 '직접 전달'로 배송 완료. 이미 택배로 발송한 건 배송 완료만 찍는다.
# 알림톡 · 배송 조회 없음. 응모권으로 바뀌었거나 재고로 되돌린 상품은 거절. commit까지 한다. 반환: 새로 완료 처리한 개수
class CompleteError(Exception):
    pass


def complete_items(db: Session, items: list[StorageItem]) -> int:
    if any(item.status in ("converted", "reclaimed") for item in items):
        db.rollback()
        raise CompleteError("쌀 응모권으로 바뀌었거나 재고로 되돌린 상품은 배송완료 처리할 수 없어요")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    done = 0
    for item in items:
        if item.status in ("ready", "requested"):
            item.status = "shipped"
            item.carrier = DIRECT_HANDOFF
            item.tracking_number = DIRECT_HANDOFF_TRACKING
            item.requested_at = item.requested_at or now
            item.shipped_at = now
            item.delivered_at = now
            done += 1
        elif item.delivered_at is None:   # 택배로 발송했는데 배송 조회에서 아직 완료가 안 잡힌 것
            item.delivered_at = now
            done += 1
    db.commit()
    return done


# 배송 조회에서 배송완료가 확인되면 같은 송장으로 나간 상품을 모두 배송 완료로 표시한다
def mark_delivered(db: Session, items: list[StorageItem]) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    changed = False
    for item in items:
        if item.delivered_at is None:
            item.delivered_at = now
            changed = True
    if changed:
        db.commit()


# 배송 자동 확인 — 서버 주기 작업(app/main.py)이 3시간마다 부른다. 회원이 배송 조회를 안 눌러도 도착하면 배송 완료가 되어 후기를 쓸 수 있다.
#   1) 택배로 발송한 지 AUTO_DELIVER_DAYS일이 지났는데 아직 배송중이면 조회 없이 배송 완료 (송장 오류 · 조회 실패 · 조회 미지원 택배사 대비)
#   2) 발송 후 TRACK_AFTER_HOURS시간이 지난 배송중 송장을 스마트택배로 조회해서, 배송완료면 그 송장의 상품을 모두 배송 완료
#      (같은 박스 = 같은 송장은 한 번만, 한 번에 TRACK_MAX_PARCELS개까지 — 오래 기다린 송장부터)
# 조회(외부 API) 중에는 DB 트랜잭션을 잡고 있지 않는다. 표시할 때 다시 잠그고 아직 미완료인 것만 바꾸므로 서버가 여러 개여도 안전하다.
# 반환: {"auto": 기간 지나 완료한 상품 수, "checked": 조회한 송장 수, "delivered": 조회로 완료한 상품 수}
AUTO_DELIVER_DAYS = 10
TRACK_AFTER_HOURS = 12
TRACK_MAX_PARCELS = 100


def sync_deliveries(db: Session, track: Optional[Callable[[str, str], dict]]) -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    in_transit = (
        StorageItem.status == "shipped",
        StorageItem.delivered_at.is_(None),
        StorageItem.carrier != DIRECT_HANDOFF,
    )

    # 1) 기간이 지난 것 — 바로 완료
    overdue = (
        db.query(StorageItem)
        .filter(*in_transit, StorageItem.shipped_at <= now - timedelta(days=AUTO_DELIVER_DAYS))
        .with_for_update()
        .all()
    )
    for item in overdue:
        item.delivered_at = now
    db.commit()

    # 2) 조회할 송장 — (택배사, 송장번호) 묶음, 오래된 발송부터. track이 없으면(배송 조회 키 없음) 1)만 한다
    if track is None:
        if overdue:
            logging.info("delivery sync: auto=%d (tracking not configured)", len(overdue))
        return {"auto": len(overdue), "checked": 0, "delivered": 0}
    parcels = (
        db.query(StorageItem.carrier, StorageItem.tracking_number, func.min(StorageItem.shipped_at))
        .filter(*in_transit, StorageItem.tracking_number.isnot(None),
                StorageItem.shipped_at <= now - timedelta(hours=TRACK_AFTER_HOURS))
        .group_by(StorageItem.carrier, StorageItem.tracking_number)
        .order_by(func.min(StorageItem.shipped_at))
        .limit(TRACK_MAX_PARCELS)
        .all()
    )
    db.rollback()   # 조회하는 동안 트랜잭션을 잡지 않는다

    checked = delivered = 0
    for carrier, tracking_number, _ in parcels:
        try:
            result = track(carrier, tracking_number)
        except Exception as e:   # 송장 오류 · 미지원 택배사 · 일시 장애 — 다음 송장으로 (기간이 지나면 1)에서 완료된다)
            logging.info("delivery sync skip %s %s: %s", carrier, tracking_number, e)
            continue
        checked += 1
        if not result.get("complete"):
            continue
        items = (
            db.query(StorageItem)
            .filter(*in_transit, StorageItem.carrier == carrier, StorageItem.tracking_number == tracking_number)
            .with_for_update()
            .all()
        )
        for item in items:
            item.delivered_at = now
        delivered += len(items)
        db.commit()

    if overdue or delivered:
        logging.info("delivery sync: auto=%d checked=%d delivered=%d", len(overdue), checked, delivered)
    return {"auto": len(overdue), "checked": checked, "delivered": delivered}


# 보관함 배송신청 기한 안내 알림톡 — 서버 주기 작업(app/main.py)이 1시간마다 부른다.
# 배송 신청 전(ready)인 응모 당첨 · 쿠지 상품 중 기한(보관함에 들어온 지 STORAGE_KEEP_DAYS일)이 한국 날짜로 정확히
# DEADLINE_NOTICE_DAYS일 뒤인 것을 회원별로 묶어 한 통. 알림 키가 "회원 · 기한 날짜"라 같은 상품으로 두 번 가지 않는다
# (그날 서버가 내내 꺼져 있었으면 그 묶음은 건너뛴다). 한밤중에 가지 않게 한국 시간 DEADLINE_NOTICE_HOURS 사이에만.
# 반환: 쌓은 알림 수 (이미 쌓인 묶음 포함)
DEADLINE_NOTICE_DAYS = 7
DEADLINE_NOTICE_HOURS = (10, 21)   # 10:00 ~ 20:59


def notify_storage_deadlines(db: Session) -> int:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    now_kst = now.replace(tzinfo=timezone.utc).astimezone(alimtalk_crud.KST)
    if not (DEADLINE_NOTICE_HOURS[0] <= now_kst.hour < DEADLINE_NOTICE_HOURS[1]):
        return 0
    target_day = now_kst.date() + timedelta(days=DEADLINE_NOTICE_DAYS)
    # 기한 = created_at + 30일. 기한의 한국 날짜가 target_day인 것 → created_at(UTC)이 그 범위 안
    day_start_utc = datetime.combine(target_day, datetime.min.time()) - timedelta(hours=9)
    lo = day_start_utc - timedelta(days=STORAGE_KEEP_DAYS)
    hi = lo + timedelta(days=1)
    rows = (
        _storage_query(db)
        .filter(
            StorageItem.status == "ready",
            StorageItem.source.in_(["raffle", "kuji"]),
            StorageItem.created_at >= lo,
            StorageItem.created_at < hi,
        )
        .order_by(StorageItem.created_at, StorageItem.storage_item_id)
        .all()
    )
    by_user: dict[int, list[tuple[StorageItem, str]]] = {}
    for row in rows:
        by_user.setdefault(row[0].user_id, []).append((row[0], _item_dict(*row)["product_name"] or "보관 상품"))
    for user_id, items in by_user.items():
        alimtalk_crud.enqueue_storage_deadline(
            db, user_id, target_day.isoformat(), [name for _, name in items],
            items[0][0].created_at + timedelta(days=STORAGE_KEEP_DAYS), DEADLINE_NOTICE_DAYS,
        )
    db.commit()
    return len(by_user)


# 보관 기한이 지난 응모 당첨·쿠지 상품을 쌀 응모권으로 바꾼다 — 서버 주기 작업(app/main.py)이 1시간마다 부른다.
# 배송 신청 전(ready)인 것만. 보관함 행을 잠그고 ready인 것만 바꾸므로 서버가 여러 개여도 한 번만 바뀐다.
# 바뀐 응모권은 보관함의 쌀 응모권(free_tickets, kind=storage_convert)으로 들어간다. 반환: 바꾼 상품 수
def convert_expired_items(db: Session) -> int:
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=STORAGE_KEEP_DAYS)
    total = 0
    while True:
        items = (
            db.query(StorageItem)
            .filter(
                StorageItem.status == "ready",
                StorageItem.source.in_(["raffle", "kuji"]),
                StorageItem.created_at <= cutoff,
            )
            .order_by(StorageItem.storage_item_id)
            .limit(CONVERT_BATCH)
            .with_for_update()
            .all()
        )
        if not items:
            db.rollback()
            return total
        raffle_ids = {i.raffle_product_id for i in items if i.raffle_product_id}
        kuji_ids = {i.kuji_set_id for i in items if i.kuji_set_id}
        prize_ids = {i.kuji_prize_id for i in items if i.kuji_prize_id}
        raffles = {r.raffle_product_id: r for r in db.query(RaffleProduct).filter(RaffleProduct.raffle_product_id.in_(raffle_ids))} if raffle_ids else {}
        kujis = {k.kuji_set_id: k for k in db.query(KujiSet).filter(KujiSet.kuji_set_id.in_(kuji_ids))} if kuji_ids else {}
        prizes = {p.kuji_prize_id: p for p in db.query(KujiPrize).filter(KujiPrize.kuji_prize_id.in_(prize_ids))} if prize_ids else {}
        costs, links = _kuji_cost_info(db, kujis.values(), prizes.values()) if kujis else ({}, {})
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for item in items:
            n = convert_tickets(item, raffles.get(item.raffle_product_id), kujis.get(item.kuji_set_id),
                                prizes.get(item.kuji_prize_id), costs, links) or 1
            db.add_all(FreeTicket(user_id=item.user_id, kind="storage_convert", created_at=now) for _ in range(n))
            item.status = "converted"
            item.converted_at = now
            item.convert_tickets = n
        db.commit()
        total += len(items)
        logging.info("storage items converted to ssal tickets: %d", len(items))


class ReclaimError(Exception):
    pass


# 재고로 되돌리기 (관리자) — 보관 중(ready)인 응모 당첨 · 상점 구매(카드 · 쌀포인트) 상품만. 쿠지 · 번개 피하기 상품은 거절.
# 행은 지우지 않고 status = reclaimed + 처리한 관리자 · 시각을 남긴다 → 고객 보관함 · 배송 · 보관 기한 전환에서 빠진다.
# 결제 · 쌀포인트 · 상점 게시 수량(stock)은 건드리지 않는다. 등록 상품 재고는 sold에서 빠지고(crud/inventory.py),
# 장부 outflows에 reason "reclaim", quantity −개수로 나간다(crud/ledger.py). commit까지 한다
def reclaim_item(db: Session, storage_item_id: int, admin_id: int) -> StorageItem:
    item = db.query(StorageItem).filter(StorageItem.storage_item_id == storage_item_id).with_for_update().first()
    if not item:
        db.rollback()
        raise LookupError("보관함 상품을 찾을 수 없습니다")
    reason = None
    if item.source not in ("raffle", "store"):
        reason = "응모 당첨 · 상점 구매 상품만 재고로 되돌릴 수 있어요"
    elif item.status == "reclaimed":
        reason = "이미 재고로 되돌린 상품이에요"
    elif item.status != "ready":
        reason = "보관 중인 상품만 되돌릴 수 있어요 (배송 신청 · 발송 · 응모권 전환된 상품은 안 돼요)"
    if reason:
        db.rollback()
        raise ReclaimError(reason)
    item.status = "reclaimed"
    item.reclaimed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    item.reclaimed_by = admin_id
    db.commit()
    db.refresh(item)
    return item


# 보관함 상품 1건 (상태 상관없이) — 관리자 처리 결과 응답용
def get_storage_item_dict(db: Session, storage_item_id: int) -> Optional[dict]:
    row = _storage_query(db).filter(StorageItem.storage_item_id == storage_item_id).first()
    return {**_item_dict(*row), "convert_tickets": None} if row else None
