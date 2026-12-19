"""
구름 낚시 (컨텐츠) — 한 번 던질 때마다 카드 1,000원(포트원)을 내고, 결제가 확인되는 순간 서버가 등급을 정해 보상까지 지급한다.
화면은 서버가 준 결과를 연출만 한다 (릴 감기 같은 조작은 결과에 영향 없음).

  등급(높은 것부터) SS 운룡 · S 황금 번개어 · A+ 뭔가 하려던 구름 · A 천둥 잉어 · B 빗방울 붕어 · C 구름 송사리
  확률 · 보상 · 시즌 재고는 관리자가 바꾼다 (fishing_tiers). 저장 전에는 app/core/fishing_defaults.py 기본값.

열리는 조건 (closed_reason) — 하나라도 어긋나면 "상품 준비 중"으로 닫고 결제도 받지 않는다:
  - 여섯 등급 확률 합계가 정확히 100%(1,000,000ppm)
  - 실제 상품 등급(SS · S)은 등록 상품이 골라져 있고 실제 재고가 1개 이상
  - 시즌 재고(운룡 1마리 등)가 남아 있음 — 운룡이 낚이면 바로 닫힌다

한 번만 일어나게: 카드 결제는 결제 행 잠금 + payment_id(=idempotency_key, unique)로, 쌀포인트 · 응모권 결제(설정으로 켤 때)는
회원 행 잠금 + 화면이 만든 키로 막는다. 같은 키로 다시 부르면 처음 결과를 그대로 돌려준다.
등급 행을 잠그고 추첨하므로 운룡 1마리를 두 사람이 동시에 낚을 수 없다.
"""
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.fishing_defaults import (
    DEFAULT_TIERS, FISHING_PRICE, FISHING_TICKET_PRICE, PPM, TEASE_PERCENT, TIER_ORDER,
)
from app.crud import content_prize as content_prize_crud
from app.crud import point as point_crud
from app.crud import referral as referral_crud
from app.models.fishing import FishingCast, FishingTier
from app.models.inventory import InventoryItem
from app.models.user import User

REWARD_KINDS = ("point", "ticket", "goods")
HIGH_TIERS = ("SS", "S")            # 천장 계산 — 이 등급이 나오면 다시 0부터 센다
LEGEND_TIERS = ("SS", "S", "A+")    # 메인 화면 "당첨 소식"에 띄우는 등급 (운룡 · 번개 · 뭔가 하려던 구름)
TEASE_TIERS = ("SS", "S", "A+", "A")      # 승급 연출이 붙을 수 있는 등급 (B 색 → 진짜 색, 위로만)
UNREVEALED_WINDOW = timedelta(days=3)   # 결과를 못 보고 나간 판을 다시 보여주는 기간


class FishingError(Exception):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def reward_label(kind: str, amount: int, name: Optional[str]) -> str:
    if kind == "point":
        return f"쌀포인트 {amount:,}P"
    if kind == "ticket":
        return f"쌀 응모권 {amount}장"
    return name or "상품"


def _tier_dict(t) -> dict:
    get = (lambda k: t[k]) if isinstance(t, dict) else (lambda k: getattr(t, k))
    d = {k: get(k) for k in ("tier", "fish_name", "reward_kind", "reward_amount", "weight_ppm", "season_stock")}
    d["catalog_item_id"] = t.get("catalog_item_id") if isinstance(t, dict) else t.catalog_item_id
    d["reward_image_url"] = t.get("reward_image_url") if isinstance(t, dict) else t.reward_image_url
    d["reward_name"] = reward_label(d["reward_kind"], d["reward_amount"], get("reward_name"))
    return d


def _rows(db: Session, for_update: bool = False) -> list[FishingTier]:
    q = db.query(FishingTier)
    if for_update:
        q = q.with_for_update()
    rows = {r.tier: r for r in q.all()}
    return [rows[t] for t in TIER_ORDER if t in rows]


def get_tiers(db: Session) -> list[dict]:
    """등급 설정 (높은 등급부터). 관리자가 저장하기 전에는 기본값"""
    rows = _rows(db)
    return [_tier_dict(r) for r in rows] if rows else [_tier_dict(t) for t in DEFAULT_TIERS]


# 설정이 열 수 있는 상태인지 — 관리자에게 보여줄 자세한 이유 (없으면 None)
def config_problem(tiers: list[dict]) -> Optional[str]:
    if [t["tier"] for t in tiers] != list(TIER_ORDER):
        return "여섯 등급(SS · S · A+ · A · B · C)이 모두 있어야 해요"
    if any(t["weight_ppm"] < 0 for t in tiers):
        return "확률은 0 이상이어야 해요"
    total = sum(t["weight_ppm"] for t in tiers)
    if total != PPM:
        return f"확률 합계가 100%가 아니에요 (지금 {total / 10_000:g}%)"
    for t in tiers:
        if t["reward_kind"] == "goods" and not t["catalog_item_id"]:
            return f"{t['tier']} {t['fish_name']}: 보상으로 줄 등록 상품을 골라 주세요"
    return None


def _goods_stock(db: Session, tiers: list[dict]) -> dict[int, int]:
    return content_prize_crud.goods_stock(db, [t["catalog_item_id"] for t in tiers if t["reward_kind"] == "goods"])


# 지금 던질 수 없는 이유 — 화면에 그대로 보여준다 (없으면 None)
def closed_reason(db: Session, tiers: list[dict]) -> Optional[str]:
    if config_problem(tiers):
        return "곧 새 상품을 준비해서 열게요. 조금만 기다려 주세요."
    for t in tiers:
        if t["weight_ppm"] > 0 and t["season_stock"] is not None and t["season_stock"] <= 0:
            if t["tier"] == "SS":
                return f"{t['fish_name']}이 낚였어요! 새 상품을 준비하고 있어요. 조금만 기다려 주세요."
            return "상품 준비 중이에요. 조금만 기다려 주세요."
    stock = _goods_stock(db, tiers)
    for t in tiers:
        if t["weight_ppm"] > 0 and t["reward_kind"] == "goods" and stock.get(t["catalog_item_id"], 0) <= 0:
            return "상품 재고를 채우는 중이에요. 조금만 기다려 주세요."
    return None


def pay_methods() -> list[str]:
    methods = []
    if settings.FISHING_CARD_PAY_ENABLED:
        methods.append("card")
    if settings.FISHING_POINT_PAY_ENABLED:
        methods.append("point")
    if settings.FISHING_TICKET_PAY_ENABLED:
        methods.append("ticket")
    return methods


# 천장 — S 이상이 마지막으로 나온 뒤 던진 횟수
def casts_since_high(db: Session, user_id: int) -> int:
    last_high = (
        db.query(FishingCast.cast_id)
        .filter(FishingCast.user_id == user_id, FishingCast.tier.in_(HIGH_TIERS))
        .order_by(FishingCast.cast_id.desc()).limit(1).scalar()
    )
    q = db.query(FishingCast).filter(FishingCast.user_id == user_id)
    if last_high:
        q = q.filter(FishingCast.cast_id > last_high)
    return q.count()


# 공개 확률표 · 운룡 재고 · 가격 · 결제 수단 · (로그인했으면) 천장 진행도
def public_config(db: Session, user_id: Optional[int]) -> dict:
    tiers = get_tiers(db)
    reason = closed_reason(db, tiers)
    ss = next((t for t in tiers if t["tier"] == "SS"), None)
    pity = None
    if settings.FISHING_PITY_ENABLED:
        pity = {"count": settings.FISHING_PITY_COUNT, "progress": casts_since_high(db, user_id) if user_id else 0}
    return {
        "price": FISHING_PRICE,
        "ticket_price": FISHING_TICKET_PRICE,
        "pay_methods": pay_methods(),
        "open": reason is None,
        "closed_reason": reason,
        "tiers": [
            {
                "tier": t["tier"], "fish_name": t["fish_name"], "reward_kind": t["reward_kind"],
                "reward_amount": t["reward_amount"], "reward_name": t["reward_name"],
                "reward_image_url": t["reward_image_url"], "weight_ppm": t["weight_ppm"],
            }
            for t in tiers
        ],
        "ss_remaining": ss["season_stock"] if ss else None,
        "pity": pity,
    }


# 등급 추첨 — 0 ~ 999,999 중 하나를 뽑아 높은 등급부터 확률 구간에 넣는다 (서버 secrets 난수)
def roll(tiers: list[dict], rand: Optional[int] = None) -> str:
    r = secrets.randbelow(PPM) if rand is None else rand
    acc = 0
    for t in tiers:
        acc += t["weight_ppm"]
        if r < acc:
            return t["tier"]
    return tiers[-1]["tier"]   # 합계가 100%면 오지 않는다


def cast_dict(c: FishingCast) -> dict:
    return {
        "cast_id": c.cast_id,
        "payment_id": c.payment_id,
        "pay_method": c.pay_method,
        "tier": c.tier,
        "fish_name": c.fish_name,
        "reward_kind": c.reward_kind,
        "reward_amount": c.reward_amount,
        "reward_name": c.reward_name,
        "reward_image_url": c.reward_image_url,
        "tease": bool(c.tease),
        "pity": bool(c.pity),
        "created_at": c.created_at,
        "revealed": c.revealed_at is not None,
    }


def _by_key(db: Session, key: str) -> Optional[FishingCast]:
    return db.query(FishingCast).filter(FishingCast.idempotency_key == key).first()


# 한 번 던지기 — 등급을 정하고 보상을 지급해 기록한다 (commit은 부른 쪽에서). 이미 같은 키로 던졌으면 그 기록을 돌려준다.
# 열 수 없는 상태면 FishingError (카드 결제는 결제를 취소한다)
def _cast(db: Session, user_id: int, key: str, pay_method: str, price: int, payment_id: Optional[str] = None) -> FishingCast:
    existing = _by_key(db, key)
    if existing:
        return existing

    rows = _rows(db, for_update=True)   # 등급 행 잠금 — 시즌 재고(운룡)를 두 사람이 동시에 가져가지 않게
    tiers = [_tier_dict(r) for r in rows] if rows else [_tier_dict(t) for t in DEFAULT_TIERS]
    reason = closed_reason(db, tiers)
    if reason:
        raise FishingError(reason)

    pity = False
    tier = roll(tiers)
    if settings.FISHING_PITY_ENABLED and TIER_ORDER.index(tier) > TIER_ORDER.index("S"):
        if casts_since_high(db, user_id) + 1 >= settings.FISHING_PITY_COUNT:
            tier, pity = "S", True
    t = next(x for x in tiers if x["tier"] == tier)

    row = next((r for r in rows if r.tier == tier), None)
    if row is not None and row.season_stock is not None:
        row.season_stock -= 1   # closed_reason에서 1 이상인 것을 확인했다

    now = _utcnow()
    cast = FishingCast(
        user_id=user_id, idempotency_key=key, payment_id=payment_id, pay_method=pay_method, price=price,
        tier=tier, fish_name=t["fish_name"], reward_kind=t["reward_kind"], reward_amount=t["reward_amount"],
        reward_name=t["reward_name"], reward_image_url=t["reward_image_url"], catalog_item_id=t["catalog_item_id"],
        tease=tier in TEASE_TIERS and secrets.randbelow(100) < TEASE_PERCENT,
        pity=pity, created_at=now,
    )
    db.add(cast)
    db.flush()
    prize = {
        "kind": t["reward_kind"], "amount": t["reward_amount"], "name": t["reward_name"],
        "image_url": t["reward_image_url"], "catalog_item_id": t["catalog_item_id"],
    }
    cast.storage_item_id = content_prize_crud.grant(
        db, "fishing", prize, user_id, cast.cast_id, f"구름 낚시 {tier} {t['fish_name']}",
    )
    return cast


# 카드 결제 지급 — app/crud/payment.py _fulfill에서 결제 행을 잠근 채 부른다
def fulfill_card_cast(db: Session, user_id: int, payment_id: str, amount: int) -> FishingCast:
    if amount != FISHING_PRICE:
        raise FishingError("결제 금액이 맞지 않아요")
    return _cast(db, user_id, payment_id, "card", amount, payment_id=payment_id)


def check_can_cast(db: Session) -> None:
    reason = closed_reason(db, get_tiers(db))
    if reason:
        raise FishingError(reason)


def _clean_key(key: str) -> str:
    key = (key or "").strip()
    if not 8 <= len(key) <= 64 or not all(c.isalnum() or c in "-_" for c in key):
        raise FishingError("요청 키가 올바르지 않아요. 새로고침 후 다시 시도해 주세요.")
    return key


# 쌀포인트 · 쌀 응모권으로 던지기 (설정으로 켰을 때만) — 차감 · 추첨 · 지급을 한 트랜잭션으로. commit까지 한다
def cast_without_card(db: Session, user_id: int, key: str, pay_method: str) -> FishingCast:
    if pay_method not in pay_methods() or pay_method == "card":
        raise FishingError("지금은 이 방법으로 던질 수 없어요")
    full_key = f"pt:{user_id}:{_clean_key(key)}"
    db.query(User.user_id).filter(User.user_id == user_id).with_for_update().first()
    existing = _by_key(db, full_key)
    if existing:
        db.rollback()
        return existing
    try:
        if pay_method == "point":
            cast = _cast(db, user_id, full_key, "point", FISHING_PRICE)
            try:
                point_crud.apply_point_change(
                    db, user_id=user_id, amount=-FISHING_PRICE, reason="fishing_entry",
                    reference_id=cast.cast_id, description="구름 낚시",
                )
            except ValueError:
                raise FishingError(f"쌀포인트가 부족해요. 한 번 던지려면 {FISHING_PRICE:,}P가 필요해요.")
        else:
            tickets = referral_crud.lock_unused_tickets(db, user_id, FISHING_TICKET_PRICE)
            if len(tickets) < FISHING_TICKET_PRICE:
                raise FishingError(f"쌀 응모권이 부족해요. 한 번 던지려면 {FISHING_TICKET_PRICE}장이 필요해요.")
            cast = _cast(db, user_id, full_key, "ticket", 0)
            now = _utcnow()
            for t in tickets:
                t.fishing_cast_id = cast.cast_id
                t.used_at = now
    except FishingError:
        db.rollback()
        raise
    db.commit()
    return cast


def get_cast_by_payment(db: Session, user_id: int, payment_id: str) -> Optional[FishingCast]:
    return db.query(FishingCast).filter(FishingCast.user_id == user_id, FishingCast.payment_id == payment_id).first()


# 결과를 못 보고 나간 판(결제창을 닫았는데 서버가 마무리한 판 · 연출 중 새로고침) — 가장 오래된 것부터 하나
def next_unrevealed(db: Session, user_id: int) -> Optional[FishingCast]:
    return (
        db.query(FishingCast)
        .filter(FishingCast.user_id == user_id, FishingCast.revealed_at.is_(None),
                FishingCast.created_at >= _utcnow() - UNREVEALED_WINDOW)
        .order_by(FishingCast.cast_id.asc()).first()
    )


def mark_revealed(db: Session, user_id: int, cast_id: int) -> bool:
    cast = db.query(FishingCast).filter(FishingCast.cast_id == cast_id, FishingCast.user_id == user_id).first()
    if not cast:
        return False
    if cast.revealed_at is None:
        cast.revealed_at = _utcnow()
        db.commit()
    return True


# 마이페이지 "내 조과" — 최근 기록과 등급별 마리 수
def history(db: Session, user_id: int, limit: int = 100) -> dict:
    casts = (
        db.query(FishingCast).filter(FishingCast.user_id == user_id)
        .order_by(FishingCast.cast_id.desc()).limit(limit).all()
    )
    from sqlalchemy import func
    counts = dict(
        db.query(FishingCast.tier, func.count(FishingCast.cast_id))
        .filter(FishingCast.user_id == user_id, FishingCast.revealed_at.isnot(None))   # 연출 전 결과는 세지 않는다 (스포일러)
        .group_by(FishingCast.tier).all()
    )
    return {
        "total": sum(int(v) for v in counts.values()),
        "counts": {t: int(counts.get(t, 0)) for t in TIER_ORDER},
        "casts": [cast_dict(c) for c in casts],
    }


# 사이트 공지용 — 최근에 높은 등급(SS · S)을 낚은 사람들
def recent_legends(db: Session, limit: int = 10) -> list[dict]:
    rows = (
        db.query(FishingCast, User.nickname)
        .join(User, User.user_id == FishingCast.user_id)
        .filter(FishingCast.tier.in_(LEGEND_TIERS), FishingCast.revealed_at.isnot(None))   # 본인이 연출을 본 뒤에 알린다
        .order_by(FishingCast.cast_id.desc()).limit(limit).all()
    )
    return [
        {"cast_id": c.cast_id, "tier": c.tier, "fish_name": c.fish_name, "reward_name": c.reward_name,
         "nickname": nickname, "created_at": c.created_at}
        for c, nickname in rows
    ]


# ---------- 관리자 ----------

def admin_view(db: Session) -> dict:
    tiers = get_tiers(db)
    stock = _goods_stock(db, tiers)
    for t in tiers:
        t["stock"] = stock.get(t["catalog_item_id"]) if t["reward_kind"] == "goods" else None
    return {
        "saved": bool(_rows(db)),
        "tiers": tiers,
        "problem": config_problem(tiers),
        "closed_reason": closed_reason(db, tiers),
        "price": FISHING_PRICE,
        "pay_methods": pay_methods(),
        "pity_enabled": settings.FISHING_PITY_ENABLED,
        "pity_count": settings.FISHING_PITY_COUNT,
    }


# 관리자 저장 — 여섯 등급을 통째로 바꾼다. 확률 합계가 100%가 아니면 거부. commit까지 한다
def set_tiers(db: Session, rows: list[dict], admin_id: int) -> dict:
    by_tier = {r["tier"]: r for r in rows}
    if sorted(by_tier) != sorted(TIER_ORDER) or len(rows) != len(TIER_ORDER):
        raise FishingError("여섯 등급(SS · S · A+ · A · B · C)을 모두 보내 주세요")
    item_ids = [r.get("catalog_item_id") for r in rows if r["reward_kind"] == "goods" and r.get("catalog_item_id")]
    items = {i.item_id: i for i in db.query(InventoryItem).filter(InventoryItem.item_id.in_(item_ids))} if item_ids else {}

    existing = {r.tier: r for r in _rows(db, for_update=True)}
    now = _utcnow()
    clean = []
    for tier in TIER_ORDER:
        r = by_tier[tier]
        fish = (r.get("fish_name") or "").strip()
        if not fish or len(fish) > 50:
            raise FishingError(f"{tier}: 물고기 이름을 50자 안으로 넣어 주세요")
        kind = r["reward_kind"]
        if kind not in REWARD_KINDS:
            raise FishingError(f"{tier}: 보상 종류를 골라 주세요")
        weight = int(r.get("weight_ppm") or 0)
        if weight < 0 or weight > PPM:
            raise FishingError(f"{tier}: 확률은 0~100% 사이로 넣어 주세요")
        amount = int(r.get("reward_amount") or 0)
        catalog_item_id, image_url, name = None, None, (r.get("reward_name") or "").strip()
        if kind in ("point", "ticket"):
            if amount <= 0:
                raise FishingError(f"{tier}: {'쌀포인트' if kind == 'point' else '쌀 응모권 장수'}를 1 이상으로 넣어 주세요")
            if kind == "ticket" and amount > 100:
                raise FishingError(f"{tier}: 쌀 응모권은 한 번에 100장까지예요")
            name = reward_label(kind, amount, None)
        else:
            item = items.get(r.get("catalog_item_id"))
            if item is None or item.deleted_at is not None:
                raise FishingError(f"{tier}: 보상으로 줄 등록 상품을 골라 주세요")
            catalog_item_id, amount = item.item_id, 1
            # 사진 — 관리자가 직접 올린 사진(reward_image_url)이 있으면 그것, 없으면 등록 상품 사진
            custom = (r.get("reward_image_url") or "").strip()
            if custom and (not custom.startswith("https://") or len(custom) > 500):
                raise FishingError(f"{tier}: 상품 사진 주소가 올바르지 않아요. 사진을 다시 올려 주세요")
            image_url = custom or item.image_url
            name = name or item.name
        if len(name) > 200:
            raise FishingError(f"{tier}: 보상 이름이 너무 길어요")
        season = r.get("season_stock")
        if season is not None:
            season = int(season)
            if season < 0:
                raise FishingError(f"{tier}: 시즌 재고는 0 이상이어야 해요")
        clean.append(dict(tier=tier, fish_name=fish, reward_kind=kind, reward_amount=amount,
                          catalog_item_id=catalog_item_id, reward_name=name, reward_image_url=image_url,
                          weight_ppm=weight, season_stock=season))

    total = sum(c["weight_ppm"] for c in clean)
    if total != PPM:
        raise FishingError(f"확률 합계가 100%가 되어야 해요 (지금 {total / 10_000:g}%)")

    for c in clean:
        row = existing.get(c["tier"])
        if row is None:
            row = FishingTier(tier=c["tier"])
            db.add(row)
        for k, v in c.items():
            setattr(row, k, v)
        row.updated_by = admin_id
        row.updated_at = now
    db.commit()
    return admin_view(db)
