from sqlalchemy import JSON, Column, Integer, String, Text, DateTime, Enum, ForeignKey
from sqlalchemy.sql import func
from app.database import Base

class RaffleProduct(Base):
    __tablename__ = "raffle_products"
    raffle_product_id = Column(Integer, primary_key=True, autoincrement=True)
    admin_id           = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    product_name        = Column(String(200), nullable=False)
    description          = Column(Text, nullable=True)
    price_krw            = Column(Integer, nullable=False)
    ticket_price         = Column(Integer, nullable=False)   # 응모권 1장당 가격(원)
    total_slots          = Column(Integer, nullable=False)
    image_url            = Column(String(500), nullable=True)
    gallery_urls         = Column(JSON, nullable=True)   # 상세 사진 주소 목록 ("사진 더 보기", 대표 사진 다음 순서) — app/crud/gallery.py
    # funding: 상점 상품의 응모 전환 모금 중 (응모권 1/3이 팔리면 open으로 전환, ends_at = 모금 마감)
    status               = Column(Enum("funding", "open", "completed", "cancelled", name="raffle_status"), nullable=False, default="open", server_default="open")
    starts_at            = Column(DateTime, nullable=False)
    ends_at              = Column(DateTime, nullable=False)   # starts_at + 24시간
    sold_out_at          = Column(DateTime, nullable=True)     # 응모권이 매진된 시각 — 이 시각 + RAFFLE_DRAW_DELAY에 자동 추첨
    drawn_at             = Column(DateTime, nullable=True)
    winner_entry_number  = Column(Integer, nullable=True)     # 추첨으로 뽑힌 응모 번호
    winner_user_id       = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    # drand 공개 난수 추첨 (app/services/drand.py) — 매진 순간 추첨 시각 이후의 라운드를 정해 두고, 그 값으로 추첨한다
    drand_round          = Column(Integer, nullable=True)
    drand_randomness     = Column(String(64), nullable=True)    # 그 라운드의 난수(hex)
    drand_signature      = Column(String(192), nullable=True)   # 라운드 서명(hex) — randomness = sha256(signature)
    draw_video_url       = Column(String(500), nullable=True)  # (예전 수동 추첨의 룰렛 녹화 영상 — 자동 추첨부터는 비어 있음)
    # 상점 상품에서 전환 모금으로 만들어진 응모 — 재고 1개를 묶어 두고, 응모가 취소되면 상점으로 돌려준다
    funding_store_product_id = Column(Integer, ForeignKey("store_products.store_product_id"), nullable=True, index=True)
    converted_at         = Column(DateTime, nullable=True)     # 모금이 1/3을 넘어 응모 상품으로 전환된 시각
    # 등록 상품(inventory_items) 연결 — 재고 확인·묶기 없이 "어떤 물건인지"만. 장부가 매입 원가를 찾는 데 쓴다
    catalog_item_id      = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=True)
    created_at           = Column(DateTime, server_default=func.now())
    updated_at           = Column(DateTime, server_default=func.now(), onupdate=func.now())


class RaffleEntry(Base):
    __tablename__ = "raffle_entries"
    entry_id           = Column(Integer, primary_key=True, autoincrement=True)
    raffle_product_id  = Column(Integer, ForeignKey("raffle_products.raffle_product_id"), nullable=False)
    user_id            = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    ticket_count       = Column(Integer, nullable=False)     # 이번 응모에서 구매한 응모권 수
    amount_paid        = Column(Integer, nullable=False)     # 결제 금액(원) = ticket_count * ticket_price 스냅샷
    payment_id         = Column(String(64), ForeignKey("payments.payment_id"), unique=True, nullable=True)   # 응모 1건 = 결제 1건 (운포인트 시절 응모는 비어 있음)
    entry_number       = Column(Integer, nullable=False)     # 이 상품에 유저가 처음 응모했을 때 부여받는 번호(1부터, 유저당 1회만). 추가 구매해도 같은 유저면 값이 그대로 이어짐
    created_at         = Column(DateTime, server_default=func.now())
    result_checked_at  = Column(DateTime, nullable=True)    # 응모자가 마이페이지에서 당첨결과를 확인한 시각 (없으면 아직 안 봄)
