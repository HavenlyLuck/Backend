# 카드 결제 주문 — 응모권 · 쿠지 제비 · 결제 상점 상품 · 배송비를 포트원 결제로 낸다.
#  1) prepare: 서버가 금액을 정해 pending 주문을 만든다 (프론트는 이 payment_id·금액으로 결제창을 연다)
#  2) complete: 포트원에 결제를 직접 조회해서 PAID이고 금액이 같으면 지급한다
#     지급할 수 없으면(그 사이 매진·제비가 먼저 나감 등) 결제를 취소한다
#  3) 서버 주기 작업이 결제 후 창을 닫아버린 주문(pending)을 마저 처리하고, 취소 대기 결제를 포트원에 취소 요청한다
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.models.payment import Payment
from app.models.raffle import RaffleProduct
from app.models.kuji import KujiSet
from app.models.store import StoreProduct
from app.services import portone
from app.crud import raffle as raffle_crud
from app.crud import kuji as kuji_crud
from app.crud import store as store_crud
from app.crud import storage as storage_crud
from app.crud import point as point_crud
from app.crud import fishing as fishing_crud

# 결제창을 띄운 지 이 시간이 지나도 결제가 안 됐으면 버려진 주문으로 본다
PENDING_EXPIRE_MINUTES = 60
# 주기 작업은 이 시간이 지난 pending 주문만 건드린다 (결제창이 아직 열려 있을 수 있으므로)
RECONCILE_AFTER_MINUTES = 3
BATCH_SIZE = 20


class PaymentError(Exception):
    pass


class FulfillError(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_payment_id() -> str:
    # 포트원 paymentId는 ASCII만. 한국결제네트웍스(KPN)는 주문번호(MxIssueNO)를 32자까지만 받는다
    # → 'pay' + UUID hex 앞 29자 = 32자 (무작위 116비트라 겹칠 일은 없다)
    return f"pay{uuid.uuid4().hex[:29]}"


def create_payment(
    db: Session,
    user_id: int,
    order_type: str,
    target_id: int,
    quantity: int,
    order_name: str,
    amount: int,
    ticket_numbers: Optional[list[int]] = None,
    storage_item_ids: Optional[list[int]] = None,
    point_used: int = 0,
) -> Payment:
    payment = Payment(
        payment_id=new_payment_id(),
        user_id=user_id,
        order_type=order_type,
        target_id=target_id,
        quantity=quantity,
        ticket_numbers=ticket_numbers,
        storage_item_ids=storage_item_ids,
        order_name=order_name[:200],
        amount=amount,
        point_used=point_used,
        status="pending",
        # 만료 판단을 파이썬 UTC 기준으로 하므로 DB 기본값(DB 시간대) 대신 직접 넣는다
        created_at=_utcnow(),
        updated_at=_utcnow(),
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def _lock(db: Session, payment_id: str) -> Optional[Payment]:
    return db.query(Payment).filter(Payment.payment_id == payment_id).with_for_update().first()


# 주문 종류별 지급. 지급할 수 없으면 FulfillError, 쿠지 제비가 이미 나갔으면 그 번호들을 돌려준다
def _fulfill(db: Session, payment: Payment) -> list[int]:
    try:
        if payment.order_type == "raffle_entry":
            raffle_crud.fulfill_raffle_entry(
                db, payment.target_id, payment.user_id, payment.quantity, payment.amount, payment.payment_id,
            )
        elif payment.order_type == "store_funding":
            raffle_crud.fulfill_store_funding(
                db, payment.target_id, payment.user_id, payment.quantity, payment.amount, payment.payment_id,
            )
        elif payment.order_type == "kuji_draw":
            _, _, conflicts, _ = kuji_crud.fulfill_kuji_draw(
                db, payment.target_id, payment.user_id, list(payment.ticket_numbers or []), payment.amount, payment.payment_id,
            )
            return conflicts
        elif payment.order_type == "store_purchase":
            product, item = store_crud.fulfill_store_purchase(
                db, payment.target_id, payment.user_id, payment.quantity, "cash", payment.payment_id,
            )
            if item.amount_spent != payment.amount + (payment.point_used or 0):
                raise FulfillError("결제 금액이 상품 가격과 맞지 않습니다")
            if payment.point_used:
                # 할인 쌀포인트는 결제가 확인된 지금 차감한다 — 그 사이 다 써서 모자라면 결제를 취소한다
                try:
                    point_crud.apply_point_change(
                        db, payment.user_id, -payment.point_used, "store_discount",
                        reference_id=item.storage_item_id,
                        description=f"{product.product_name} 구매 할인 ({payment.quantity}개)"[:255],
                    )
                except ValueError:
                    raise FulfillError("할인에 쓸 쌀포인트가 부족합니다")
        elif payment.order_type == "fishing_cast":
            # 구름 낚시 — 결제가 확인된 지금 등급을 정하고 보상까지 지급한다 (결제 행 잠금 + payment_id로 한 번만)
            fishing_crud.fulfill_card_cast(db, payment.user_id, payment.payment_id, payment.amount)
        elif payment.order_type == "shipping_fee":
            storage_crud.fulfill_shipping(
                db, payment.user_id, list(payment.storage_item_ids or []), payment.target_id, payment.payment_id,
            )
    except (raffle_crud.RaffleEntryError, kuji_crud.KujiDrawError, store_crud.StorePurchaseError,
            storage_crud.ShippingRequestError, fishing_crud.FishingError, LookupError) as e:
        raise FulfillError(str(e))
    return []


# 다시 시도해도 절대 성공하지 않는 포트원 취소 오류 — PG에서 이미 취소됐거나(테스트 결제 일괄 취소 등)
# 취소할 금액이 남아 있지 않은 경우. 이때는 재시도를 멈추고 cancel_failed로 남겨 관리자가 확인한다
PERMANENT_CANCEL_ERRORS = {
    "MAX_CANCEL_COUNT_REACHED",
    "PAYMENT_NOT_PAID",
    "PAYMENT_NOT_FOUND",
    "CANCEL_AMOUNT_EXCEEDS_CANCELLABLE_AMOUNT",
    "CANCELLABLE_AMOUNT_CONSISTENCY_BROKEN",
}


# 포트원에 결제 취소를 요청한다. 잠깐의 실패면 cancel_requested로 남겨 두고 주기 작업이 다시 시도한다
def _try_cancel(db: Session, payment_id: str) -> bool:
    payment = _lock(db, payment_id)
    if not payment or payment.status != "cancel_requested":
        db.rollback()
        return payment is not None and payment.status == "cancelled"
    try:
        portone.cancel_payment(payment.payment_id, payment.cancel_reason or "주문 취소")
    except portone.PortOneError as e:
        if str(e) in PERMANENT_CANCEL_ERRORS:
            logging.error("payment cancel failed permanently (%s), needs manual check: %s", e, payment_id)
            payment.status = "cancel_failed"
            payment.cancel_reason = f"{payment.cancel_reason or '주문 취소'} — 자동 환불 실패({e}), 수동 확인 필요"[:200]
            db.commit()
            return False
        logging.exception("payment cancel failed: %s", payment_id)
        db.rollback()
        return False
    payment.status = "cancelled"
    payment.cancelled_at = _utcnow()
    db.commit()
    return True


# 다른 곳(보관함 구매 취소 등)에서 cancel_requested로 바꾼 결제를 바로 환불 요청할 때
def try_cancel_payment(db: Session, payment_id: str) -> bool:
    return _try_cancel(db, payment_id)


def _request_cancel(db: Session, payment_id: str, reason: str) -> None:
    payment = _lock(db, payment_id)
    if payment and payment.status == "pending":
        payment.status = "cancel_requested"
        payment.cancel_reason = reason
    db.commit()
    _try_cancel(db, payment_id)


# 결제 확인 후 지급. user_id를 주면 그 사람의 주문인지도 확인한다 (주기 작업은 None)
# 반환: {"status": paid|pending|failed|cancel_requested|cancelled|cancel_failed, "message", "conflicts"}
def complete_payment(db: Session, payment_id: str, user_id: Optional[int] = None) -> dict:
    payment = _lock(db, payment_id)
    if not payment or (user_id is not None and payment.user_id != user_id):
        db.rollback()
        raise LookupError("결제 내역을 찾을 수 없습니다")
    if payment.status != "pending":
        # 이미 처리된 주문 — 결제 완료 요청이 두 번 와도 같은 결과를 돌려준다
        result = {"status": payment.status, "message": payment.cancel_reason, "conflicts": []}
        db.rollback()
        return result

    try:
        paid = portone.get_payment(payment_id)
    except portone.PortOneError:
        db.rollback()
        raise PaymentError("결제 결과를 확인하지 못했습니다. 잠시 후 다시 시도해주세요")

    if not paid or paid["status"] != "PAID":
        expired = payment.created_at and payment.created_at < _utcnow() - timedelta(minutes=PENDING_EXPIRE_MINUTES)
        if (paid and paid["status"] in ("FAILED", "CANCELLED")) or (expired and (not paid or paid["status"] == "READY")):
            payment.status = "failed"
            db.commit()
            return {"status": "failed", "message": "결제가 완료되지 않았습니다", "conflicts": []}
        # 확인한 시각을 남겨 주기 작업이 오래된 주문만 붙잡고 있지 않게 돌아가며 확인한다
        payment.updated_at = _utcnow()
        db.commit()
        if not paid or paid["status"] == "READY":
            # 결제창은 열렸지만 카드 승인이 안 됨(창을 닫음 등). 늦게 승인될 수도 있으니 주문은 pending으로 두고
            # (주기 작업이 마무리), 사용자에게는 결제가 안 됐다고 알려 준다
            return {"status": "failed", "message": "결제가 완료되지 않았습니다. 다시 시도해주세요", "conflicts": []}
        return {"status": "pending", "message": "결제가 아직 완료되지 않았습니다", "conflicts": []}

    if paid["amount"] != payment.amount or paid["currency"] != "KRW":
        db.rollback()
        reason = "결제 금액이 주문 금액과 달라 결제를 취소했습니다"
        _request_cancel(db, payment_id, reason)
        return {"status": "cancelled", "message": reason, "conflicts": []}

    try:
        conflicts = _fulfill(db, payment)
        reason = "이미 다른 분이 뽑은 제비가 있어 결제를 취소했습니다" if conflicts else None
    except FulfillError as e:
        conflicts, reason = [], f"{e} — 결제를 취소했습니다"

    if reason:
        db.rollback()
        _request_cancel(db, payment_id, reason)
        return {"status": "cancelled", "message": reason, "conflicts": conflicts}

    payment.status = "paid"
    payment.paid_at = paid["paid_at"] or _utcnow()
    db.commit()
    return {"status": "paid", "message": None, "conflicts": []}


# 주기 작업 — 결제는 했는데 완료 요청이 안 온 주문(창을 닫았거나 네트워크 끊김)을 마저 처리하고,
# 취소 대기 결제(지급 실패 · 응모 취소)를 포트원에 취소 요청한다
def settle_payments(db: Session) -> None:
    cutoff = _utcnow() - timedelta(minutes=RECONCILE_AFTER_MINUTES)
    pending_ids = [
        pid for (pid,) in db.query(Payment.payment_id)
        .filter(Payment.status == "pending", Payment.created_at <= cutoff)
        .order_by(Payment.updated_at)
        .limit(BATCH_SIZE)
    ]
    cancel_ids = [
        pid for (pid,) in db.query(Payment.payment_id)
        .filter(Payment.status == "cancel_requested")
        .order_by(Payment.updated_at)
        .limit(BATCH_SIZE)
    ]
    db.rollback()

    for pid in pending_ids:
        try:
            complete_payment(db, pid)
        except Exception:
            db.rollback()
            logging.exception("payment reconcile failed: %s", pid)
    for pid in cancel_ids:
        _try_cancel(db, pid)


def get_payment(db: Session, payment_id: str) -> Optional[Payment]:
    return db.query(Payment).filter(Payment.payment_id == payment_id).first()


# 마이페이지 구매 내역 — 결제가 끝난 카드 결제(환불된 것 포함), 최신순. 상품 이름·사진은 각 상품에서 가져온다
def get_my_payments(db: Session, user_id: int) -> list[dict]:
    payments = (
        db.query(Payment)
        .filter(
            Payment.user_id == user_id,
            Payment.paid_at.isnot(None),
            Payment.status.in_(["paid", "cancel_requested", "cancelled", "cancel_failed"]),
        )
        .order_by(Payment.paid_at.desc())
        .all()
    )

    def lookup(model, key, name_col, ids):
        if not ids:
            return {}
        return {
            row[0]: (row[1], row[2])
            for row in db.query(key, name_col, model.image_url).filter(key.in_(ids))
        }

    ids_of = lambda t: {p.target_id for p in payments if p.order_type == t}
    products = {
        "raffle_entry": lookup(RaffleProduct, RaffleProduct.raffle_product_id, RaffleProduct.product_name, ids_of("raffle_entry")),
        "kuji_draw": lookup(KujiSet, KujiSet.kuji_set_id, KujiSet.title, ids_of("kuji_draw")),
        "store_purchase": lookup(StoreProduct, StoreProduct.store_product_id, StoreProduct.product_name, ids_of("store_purchase")),
        "store_funding": lookup(StoreProduct, StoreProduct.store_product_id, StoreProduct.product_name, ids_of("store_funding")),
        "shipping_fee": {},   # 상품이 아니라 주문 이름("배송비 · 상품 n개")을 그대로 보여준다
        "fishing_cast": {},   # 주문 이름("구름 낚시 1회")을 그대로
    }
    result = []
    for p in payments:
        name, image = products[p.order_type].get(p.target_id, (p.order_name, None))
        result.append({
            "payment_id": p.payment_id,
            "order_type": p.order_type,
            "target_id": p.target_id,
            "product_name": name,
            "image_url": image,
            "quantity": p.quantity,
            "amount": p.amount,
            "point_used": p.point_used or 0,
            "status": "paid" if p.status == "paid" else "refunded",
            "paid_at": p.paid_at,
        })
    return result
