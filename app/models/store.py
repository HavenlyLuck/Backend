from sqlalchemy import JSON, Boolean, Column, Integer, String, Text, DateTime, Enum, ForeignKey
from sqlalchemy.sql import func
from app.database import Base

class StoreProduct(Base):
    __tablename__ = "store_products"
    store_product_id = Column(Integer, primary_key=True, autoincrement=True)
    admin_id          = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    product_name      = Column(String(200), nullable=False)
    description       = Column(Text, nullable=True)
    pay_type          = Column(Enum("cash", "ssal", name="store_pay_type"), nullable=False)   # cash: 카드 결제(원), ssal: 쌀포인트
    # 상점 세부 탭 분류 — 결제 상점: figure/goods/card, 쌀포인트 상점: coupon/goods/avatar
    category          = Column(Enum("figure", "goods", "card", "coupon", "avatar", name="store_category"), nullable=True)
    price             = Column(Integer, nullable=False)
    stock             = Column(Integer, nullable=False)
    image_url         = Column(String(500), nullable=True)
    gallery_urls         = Column(JSON, nullable=True)   # 상세 사진 주소 목록 ("상품 상세보기"에 나오는 순서) — app/crud/gallery.py
    # 응모 전환 막기 — 랜덤 상품처럼 응모로 돌리면 안 되는 결제 상점 상품 (상세에 "응모 전환" 칸이 안 보이고, 새 모금도 열리지 않는다)
    funding_disabled  = Column(Boolean, nullable=False, default=False, server_default="0")
    # 판매 방식 — regular(일반): 개수 없이 계속 판다(재고 확인·차감 안 함). 2026-12부터 모든 상품이 일반이다
    # limited(한정: 올린 개수만큼 팔고 다 팔리면 매진)는 없앴다 — 값은 예전 기록 호환용으로만 남긴다 (마이그레이션 b2d4f6a8c0e1)
    sale_mode         = Column(Enum("limited", "regular", name="store_sale_mode"), nullable=False, default="regular", server_default="regular")
    # 등록 상품(inventory_items) 연결 — 재고 확인·묶기 없이 "어떤 물건인지"만 (장부용)
    catalog_item_id   = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=True)
    deleted_at        = Column(DateTime, nullable=True)   # 관리자가 삭제한 시각 — 구매 내역이 참조하므로 행은 남기고 목록·상세에서만 숨긴다
    created_at        = Column(DateTime, server_default=func.now())
    updated_at        = Column(DateTime, server_default=func.now(), onupdate=func.now())
    