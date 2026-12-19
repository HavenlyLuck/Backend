"""
컨텐츠 상품 — 번개 피하기(1~7단계) · 아바타 아이디어 공모전(1~3등 · 4칸째는 특별 예능상)에 거는 상품을 관리자가 칸마다 등록한다.
종류: 쌀포인트 · 쌀 응모권 · 실제 상품(등록 상품에서 고름) · 아바타 교환권.

실제 상품은 당첨되면 보관함(storage_items, catalog_item_id 연결)으로 들어가고, 재고(crud/inventory.py)의 판매 완료로 세어져
재고에서 1개 빠진다 — 상점 · 쿠지와 같은 방식이라 따로 재고를 고치지 않는다.
재고가 없으면: 번개 피하기는 새 판 시작을 막고(진행 중인 판은 끝까지), 공모전은 시상을 막는다.

  번개 피하기: 7단계가 모두 등록돼야 열린다 (내려 두면 "상품 준비 중")
  공모전: 등록 전에는 예전 기본값(1등 응모권 10장 · 2등 7장 · 3등 5장 · 특별 예능상 3장)
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.crud import point as point_crud
from app.models.content_prize import ContentPrize
from app.models.free_ticket import FreeTicket
from app.models.inventory import InventoryItem
from app.models.storage import StorageItem

SLOTS = {"lightning": 7, "idea_contest": 4}   # 공모전 4칸째 = 특별 예능상 (IDEA_FUN_SLOT)
CONTENT_LABEL = {"lightning": "번개 피하기", "idea_contest": "아이디어 공모전"}
KINDS = ("point", "ticket", "goods", "avatar_voucher")
# 공모전 기본 상품 — 관리자가 등록하기 전 (등수 → 쌀 응모권 장수)
IDEA_CONTEST_DEFAULT = {1: 10, 2: 7, 3: 5, 4: 3}
# 공모전 특별 예능상 — 등수와 따로, 가장 웃긴 아이디어 하나에 주는 상 (응모작 rank에도 4로 남는다)
IDEA_FUN_SLOT = 4


def slot_label(content: str, slot: int) -> str:
    """칸 이름 — 번개 피하기 '3단계', 공모전 '2등' · '특별 예능상'"""
    if content == "lightning":
        return f"{slot}단계"
    return "특별 예능상" if slot == IDEA_FUN_SLOT else f"{slot}등"
# 상품마다 지급하는 쌀포인트 사유 · 쌀 응모권 종류 · 보관함 출처
POINT_REASON = {"lightning": "lightning_prize", "idea_contest": "idea_contest_prize", "fishing": "fishing_prize"}
TICKET_KIND = {"lightning": "lightning", "idea_contest": "idea_contest", "fishing": "fishing"}
STORAGE_SOURCE = {"lightning": "lightning", "idea_contest": "idea_contest", "fishing": "fishing"}


class ContentPrizeError(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def default_name(kind: str, amount: int) -> str:
    if kind == "point":
        return f"쌀포인트 {amount:,}P"
    if kind == "ticket":
        return f"쌀 응모권 {amount}장"
    if kind == "avatar_voucher":
        return "아바타 교환권"
    return "상품"


def prize_dict(p: ContentPrize) -> dict:
    return {
        "stage": p.slot,   # 번개 피하기 화면은 stage로 읽는다
        "slot": p.slot,
        "kind": p.kind,
        "amount": p.amount,
        "name": p.name,
        "image_url": p.image_url,
        "catalog_item_id": p.catalog_item_id,
    }


def _rows(db: Session, content: str) -> list[ContentPrize]:
    return db.query(ContentPrize).filter(ContentPrize.content == content).order_by(ContentPrize.slot).all()


def get_prizes(db: Session, content: str) -> list[dict]:
    """등록된 상품 (칸 순서). 공모전은 아무것도 등록 안 했으면 기본값"""
    rows = _rows(db, content)
    if not rows and content == "idea_contest":
        return [
            {"stage": r, "slot": r, "kind": "ticket", "amount": n, "name": default_name("ticket", n),
             "image_url": None, "catalog_item_id": None}
            for r, n in IDEA_CONTEST_DEFAULT.items()
        ]
    return [prize_dict(p) for p in rows]


def prize_for(db: Session, content: str, slot: int) -> Optional[dict]:
    return next((p for p in get_prizes(db, content) if p["slot"] == slot), None)


def goods_stock(db: Session, item_ids) -> dict[int, int]:
    """등록 상품 id → 지금 회사에 있는 개수 = 입고 − 나간 수 + 재고 조정.
    관리자 "상품 등록" 목록의 재고와 같은 기준이다 (lib/catalog.ts) — 한정 상점에 걸어 둔 수량(reserved)은 빼지 않는다.
    상점에 올려 둔 물건도 팔리기 전까지는 회사에 있으므로, 팔리면 줄고 구매 취소하면 다시 는다."""
    from app.crud import inventory as inventory_crud   # inventory가 이 모듈을 쓰므로 함수 안에서 가져온다
    ids = sorted({i for i in item_ids if i})
    if not ids:
        return {}
    items = db.query(InventoryItem).filter(InventoryItem.item_id.in_(ids)).all()
    return {s["item_id"]: s["total_received"] - s["sold"] + s["adjusted"] for s in inventory_crud._summaries(db, items)}


def out_of_stock(db: Session, prizes: list[dict]) -> list[dict]:
    """실제 상품 중 재고가 없는 것"""
    stock = goods_stock(db, [p["catalog_item_id"] for p in prizes if p["kind"] == "goods"])
    return [p for p in prizes if p["kind"] == "goods" and stock.get(p["catalog_item_id"], 0) <= 0]


# 관리자 저장 — 그 컨텐츠의 칸을 통째로 바꾼다 (빈 목록이면 모두 내림). commit까지 한다
def set_prizes(db: Session, content: str, rows: list[dict], admin_id: int) -> list[dict]:
    if content not in SLOTS:
        raise ContentPrizeError("알 수 없는 컨텐츠예요")
    max_slot = SLOTS[content]
    slots = [r["slot"] for r in rows]
    if len(set(slots)) != len(slots):
        raise ContentPrizeError("같은 칸을 두 번 등록할 수 없어요")
    item_ids = {r.get("catalog_item_id") for r in rows if r["kind"] == "goods"}
    items = {
        i.item_id: i for i in db.query(InventoryItem).filter(InventoryItem.item_id.in_([i for i in item_ids if i]))
    } if item_ids else {}

    clean: list[ContentPrize] = []
    now = _utcnow()
    for r in sorted(rows, key=lambda r: r["slot"]):
        slot, kind = r["slot"], r["kind"]
        where = slot_label(content, slot)
        if not 1 <= slot <= max_slot:
            raise ContentPrizeError(f"칸은 {slot_label(content, 1)}~{slot_label(content, max_slot)}까지예요")
        if kind not in KINDS:
            raise ContentPrizeError(f"{where}: 상품 종류를 골라 주세요")
        amount = int(r.get("amount") or 0)
        catalog_item_id = None
        image_url = None
        name = (r.get("name") or "").strip()
        if kind in ("point", "ticket"):
            if amount <= 0:
                raise ContentPrizeError(f"{where}: {'쌀포인트' if kind == 'point' else '쌀 응모권 장수'}를 1 이상으로 넣어 주세요")
            if kind == "ticket" and amount > 100:
                raise ContentPrizeError(f"{where}: 쌀 응모권은 한 번에 100장까지예요")
            name = default_name(kind, amount)
        elif kind == "goods":
            item = items.get(r.get("catalog_item_id"))
            if item is None or item.deleted_at is not None:
                raise ContentPrizeError(f"{where}: 실제 상품을 등록 상품에서 골라 주세요")
            catalog_item_id = item.item_id
            image_url = item.image_url
            amount = 1
            name = name or item.name
        else:   # avatar_voucher
            amount = 1
            name = default_name(kind, 1)
        if len(name) > 200:
            raise ContentPrizeError(f"{where}: 상품 이름이 너무 길어요")
        clean.append(ContentPrize(
            content=content, slot=slot, kind=kind, amount=amount, catalog_item_id=catalog_item_id,
            name=name, image_url=image_url, updated_by=admin_id, updated_at=now,
        ))

    db.query(ContentPrize).filter(ContentPrize.content == content).delete(synchronize_session=False)
    db.add_all(clean)
    db.commit()
    return get_prizes(db, content)


def admin_view(db: Session, content: str) -> dict:
    """관리자 화면 — 등록된 칸 + 실제 상품 재고"""
    rows = _rows(db, content)
    prizes = [prize_dict(p) for p in rows]
    stock = goods_stock(db, [p["catalog_item_id"] for p in prizes if p["kind"] == "goods"])
    for p in prizes:
        p["stock"] = stock.get(p["catalog_item_id"]) if p["kind"] == "goods" else None
    return {
        "content": content,
        "slots": SLOTS[content],
        "prizes": prizes,
        # 공모전은 등록 전이면 기본값으로 시상한다는 것을 보여준다
        "defaults": get_prizes(db, content) if not rows and content == "idea_contest" else [],
    }


# 상품 지급 — 쌀포인트 적립 · 쌀 응모권 · 보관함(실제 상품). 아바타 교환권은 기록만 남기고 운영자가 지급. commit은 부른 쪽에서.
# 반환: 보관함에 넣었으면 그 storage_item_id
def grant(db: Session, content: str, prize: dict, user_id: int, reference_id: int, description: str) -> Optional[int]:
    kind = prize["kind"]
    now = _utcnow()
    if kind == "point":
        point_crud.apply_point_change(
            db, user_id=user_id, amount=prize["amount"], reason=POINT_REASON[content],
            reference_id=reference_id, description=description,
        )
    elif kind == "ticket":
        db.add_all(FreeTicket(user_id=user_id, kind=TICKET_KIND[content], created_at=now) for _ in range(prize["amount"]))
    elif kind == "goods":
        item = StorageItem(
            user_id=user_id, source=STORAGE_SOURCE[content], prize_name=prize["name"][:100],
            prize_image_url=prize.get("image_url"), catalog_item_id=prize.get("catalog_item_id"), quantity=1,
        )
        db.add(item)
        db.flush()
        return item.storage_item_id
    return None
