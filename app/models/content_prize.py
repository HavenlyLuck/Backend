from sqlalchemy import Column, DateTime, Enum, ForeignKey, Integer, String, UniqueConstraint
from app.database import Base


# 컨텐츠 상품 — 관리자 "상품 게시 > 컨텐츠"에서 칸마다 등록한다 (app/crud/content_prize.py)
#   content: lightning(번개 피하기, 1~7단계) · idea_contest(아바타 아이디어 공모전, 1~3등)
#   slot   : 번개 피하기는 단계, 공모전은 등수
#   kind   : point(쌀포인트 amount P) · ticket(쌀 응모권 amount장) · goods(실제 상품 — 등록 상품 catalog_item_id, 1개씩 재고에서 빠짐)
#            · avatar_voucher(아바타 교환권 — 운영자가 직접 지급)
#   name · image_url: 화면에 보이는 이름 · 사진 (실제 상품은 등록 상품에서 복사)
class ContentPrize(Base):
    __tablename__ = "content_prizes"
    __table_args__ = (UniqueConstraint("content", "slot", name="uq_content_prize_slot"),)
    content_prize_id = Column(Integer, primary_key=True, autoincrement=True)
    content          = Column(Enum("lightning", "idea_contest", name="content_prize_content"), nullable=False)
    slot             = Column(Integer, nullable=False)
    kind             = Column(Enum("point", "ticket", "goods", "avatar_voucher", name="content_prize_kind"), nullable=False)
    amount           = Column(Integer, nullable=False)
    catalog_item_id  = Column(Integer, ForeignKey("inventory_items.item_id"), nullable=True)
    name             = Column(String(200), nullable=False)
    image_url        = Column(String(500), nullable=True)
    updated_by       = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    updated_at       = Column(DateTime, nullable=False)
