from sqlalchemy import Boolean, Column, Integer, String, Text, Date, DateTime, Enum, ForeignKey, UniqueConstraint
from sqlalchemy.sql import func
from app.database import Base


# 재고 품목 — 떼 온 물건 하나 (같은 물건을 여러 번 입고하면 입고 기록만 늘어난다)
class InventoryItem(Base):
    __tablename__ = "inventory_items"
    item_id    = Column(Integer, primary_key=True, autoincrement=True)
    name       = Column(String(200), nullable=False)
    image_url  = Column(String(500), nullable=True)
    memo       = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)   # 상품 설명 · 상품정보제공고시 — 상품 등록 때 "재고에서 고르기"로 그대로 복사된다
    # 관리자 "상품 등록"에서 지운 시각 — 이미 게시한 상품·입고 기록이 참조할 수 있어 행은 남기고 목록에서만 숨긴다
    deleted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


# 입고 기록 — 언제 몇 개를 얼마에 사 왔는지. 평균 원가는 이 단가들의 수량 가중 평균
class InventoryReceipt(Base):
    __tablename__ = "inventory_receipts"
    receipt_id  = Column(Integer, primary_key=True, autoincrement=True)
    item_id     = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=False, index=True)
    quantity    = Column(Integer, nullable=False)
    unit_cost   = Column(Integer, nullable=False)    # 1개당 매입 단가(원, 부가세 포함)
    received_at = Column(Date, nullable=False)       # 매입일
    supplier    = Column(String(100), nullable=True)
    memo        = Column(String(255), nullable=True)
    tax_free    = Column(Boolean, nullable=False, default=False, server_default="0")   # 면세로 떼 온 입고 (장부가 과세분만 부가세를 나눈다)
    created_at  = Column(DateTime, server_default=func.now())


# 품목을 어느 상품에 올렸는지. 판매 중 · 판매 완료 수량은 저장하지 않고 상품 상태에서 계산한다
# (crud/inventory.py의 _link_usage) — 결제·추첨·취소 흐름이 재고를 따로 고칠 필요가 없다.
#   raffle        : raffle_products.raffle_product_id (1개)
#   store         : store_products.store_product_id (판매 수량만큼)
#   kuji_prize    : kuji_prizes.kuji_prize_id (그 상의 개수만큼)
#   kuji_last_one : kuji_sets.kuji_set_id (라스트원상 1개)
class InventoryLink(Base):
    __tablename__ = "inventory_links"
    __table_args__ = (UniqueConstraint("product_type", "product_id", name="uq_inventory_link_product"),)
    link_id      = Column(Integer, primary_key=True, autoincrement=True)
    item_id      = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=False, index=True)
    product_type = Column(Enum("raffle", "store", "kuji_prize", "kuji_last_one", name="inventory_product_type"), nullable=False)
    product_id   = Column(Integer, nullable=False)
    created_at   = Column(DateTime, server_default=func.now())


# 재고 조정 — 입고 기록을 고치지 않고 실물 수량만 맞춘다 (파손 · 분실 · 실사 차이 · 증정).
# quantity: + 늘림 / − 줄임 (0 아님). 입고 합계 · 평균 단가에는 안 들어가고 재고(available)에만 더한다.
# 장부 outflows에는 reason "adjust", quantity = −조정 수량 (줄이면 출고 +) 으로 나간다 (crud/ledger.py)
class InventoryAdjustment(Base):
    __tablename__ = "inventory_adjustments"
    adjustment_id = Column(Integer, primary_key=True, autoincrement=True)
    item_id       = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=False, index=True)
    quantity      = Column(Integer, nullable=False)
    reason        = Column(Enum("damaged", "lost", "count", "giveaway", "other", name="inventory_adjust_reason"), nullable=False)
    memo          = Column(String(255), nullable=True)   # other면 필수
    admin_id      = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    created_at    = Column(DateTime, nullable=False)


# 부대비용 — 택배비 · 광고비처럼 물건 값이 아닌 돈
class Expense(Base):
    __tablename__ = "expenses"
    expense_id = Column(Integer, primary_key=True, autoincrement=True)
    spent_on   = Column(Date, nullable=False, index=True)
    label      = Column(String(100), nullable=False)
    amount     = Column(Integer, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
