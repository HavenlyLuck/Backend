from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Enum
from sqlalchemy.sql import func
from app.database import Base

class PointWallet(Base):
    __tablename__ = "point_wallets"
    wallet_id  = Column(Integer, primary_key=True, autoincrement=True)
    user_id    = Column(Integer, ForeignKey("users.user_id"), unique=True, nullable=False)
    ssal_point = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


# 쌀포인트 거래 내역 (운포인트는 없어지고 쌀포인트만 남았다)
class PointTransaction(Base):
    __tablename__ = "point_transactions"
    transaction_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id        = Column(Integer, ForeignKey("users.user_id"), nullable=False)
    amount         = Column(Integer, nullable=False)   # 지급 +, 차감 -
    balance_after  = Column(Integer, nullable=False)   # 거래 직후 잔액 스냅샷
    reason         = Column(Enum("store_purchase", "admin_grant", "raffle_consolation", "avatar_purchase", "withdrawal", "store_discount", "store_discount_refund", "kuji_prize", "storage_convert", "attendance", "lightning_entry", "lightning_prize", "idea_contest_prize", "fishing_entry", "fishing_prize", name="point_transaction_reason"), nullable=False)   # raffle_consolation: 낙첨 보상, avatar_purchase: 아바타 아이템 구매, withdrawal: 회원 탈퇴로 소멸, store_discount: 결제 상점 구매 할인에 사용, store_discount_refund: 그 구매 취소로 돌려받음, kuji_prize: 쿠지 쌀포인트 상 당첨, storage_convert: (쓰지 않음 — 보관 기한 전환은 쌀 응모권으로 준다), attendance: 출석체크, lightning_entry: 번개 피하기 참가비, lightning_prize: 번개 피하기 쌀포인트 상품, idea_contest_prize: 아이디어 공모전 쌀포인트 상품, fishing_entry: 구름 낚시 쌀포인트 결제(설정을 켰을 때), fishing_prize: 구름 낚시 쌀포인트 보상
    reference_id   = Column(Integer, nullable=True)   # 연관 엔티티 id (예: raffle_products.raffle_product_id)
    description    = Column(String(255), nullable=True)
    created_at     = Column(DateTime, server_default=func.now())
