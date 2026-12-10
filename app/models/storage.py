from sqlalchemy import Column, Integer, String, DateTime, Enum, ForeignKey
from sqlalchemy.sql import func
from app.database import Base

class StorageItem(Base):
    __tablename__ = "storage_items"
    storage_item_id   = Column(Integer, primary_key=True, autoincrement=True)
    user_id           = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    source            = Column(Enum("raffle", "store", "kuji", "lightning", "idea_contest", "fishing", name="storage_source"), nullable=False)
    raffle_product_id = Column(Integer, ForeignKey("raffle_products.raffle_product_id"), unique=True, nullable=True)   # 당첨 상품 (상품당 1건)
    store_product_id  = Column(Integer, ForeignKey("store_products.store_product_id"), nullable=True)                 # 상점 구매 상품
    kuji_set_id       = Column(Integer, ForeignKey("kuji_sets.kuji_set_id"), nullable=True)      # 쿠지 당첨 (라스트원상은 kuji_prize_id 없이 이것만)
    kuji_prize_id     = Column(Integer, ForeignKey("kuji_prizes.kuji_prize_id"), nullable=True)
    # 컨텐츠(번개 피하기 · 아이디어 공모전) 실제 상품 — 연결된 상품 행이 없어 이름 · 사진을 복사해 두고, 등록 상품(catalog_item_id)으로 재고에서 뺀다
    prize_name        = Column(String(100), nullable=True)
    prize_image_url   = Column(String(500), nullable=True)
    catalog_item_id   = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=True, index=True)
    quantity          = Column(Integer, nullable=False, default=1, server_default="1")
    amount_spent      = Column(Integer, nullable=True)     # 쓴 금액 스냅샷 — 결제 상점·쿠지는 원, 쌀포인트 상점은 쌀포인트
    payment_id        = Column(String(64), ForeignKey("payments.payment_id"), nullable=True)   # 카드 결제로 받은 경우 그 결제
    # converted: 보관 기한(30일) 안에 배송 신청하지 않아 쌀 응모권으로 바뀐 상품 — 보관함에서는 빠지고 장부용으로 행만 남는다
    # reclaimed: 관리자가 재고로 되돌린 상품 (팀 당첨 등) — 보관함 · 배송 · 보관 기한 전환에서 빠지고 장부용으로 행만 남는다.
    #            결제 · 쌀포인트 · 상점 게시 수량은 그대로 두고, 등록 상품 재고(sold)에서만 빠진다 (crud/storage.reclaim_item)
    status            = Column(Enum("ready", "requested", "shipped", "converted", "reclaimed", name="storage_status"), nullable=False, default="ready", server_default="ready")
    reclaimed_at      = Column(DateTime, nullable=True)    # 재고로 되돌린 시각
    reclaimed_by      = Column(Integer, ForeignKey("users.user_id"), nullable=True)   # 되돌린 관리자
    converted_at      = Column(DateTime, nullable=True)    # 쌀 응모권으로 바뀐 시각
    convert_tickets   = Column(Integer, nullable=True)     # 그때 준 쌀 응모권 장수
    # 사진 후기 보상(쌀 응모권 1장)을 준 시각 — 후기와 따로 남겨서, 후기를 지우고 다시 써도 또 주지 않는다
    review_rewarded_at = Column(DateTime, nullable=True)
    address_id        = Column(Integer, ForeignKey("shipping_addresses.address_id"), nullable=True)   # 배송 신청 시 선택한 배송지
    shipping_payment_id = Column(String(64), ForeignKey("payments.payment_id"), nullable=True, index=True)  # 배송 신청 때 낸 배송비 결제 (같이 신청한 상품끼리 같다)
    requested_at      = Column(DateTime, nullable=True)
    carrier           = Column(String(30), nullable=True)    # 발송 처리 때 관리자가 입력한 택배사
    tracking_number   = Column(String(50), nullable=True)    # 송장번호
    shipped_at        = Column(DateTime, nullable=True)
    delivered_at      = Column(DateTime, nullable=True)    # 배송 조회에서 '배송완료'가 확인된 시각 (없으면 배송중)
    created_at        = Column(DateTime, server_default=func.now())
    updated_at        = Column(DateTime, server_default=func.now(), onupdate=func.now())
