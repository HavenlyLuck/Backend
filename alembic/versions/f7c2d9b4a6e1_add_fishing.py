"""구름 낚시 (컨텐츠)

- fishing_tiers: 등급(SS · S · A · B · C)별 물고기 · 보상 · 확률(ppm) · 시즌 재고
- fishing_casts: 한 번 던지기 기록 (idempotency_key unique — 같은 결제 · 같은 키로는 한 번만)
- payments.order_type: fishing_cast (카드 1,000원)
- storage_items.source / point_transactions.reason / free_tickets.kind: 구름 낚시 보상 · 결제
- free_tickets.fishing_cast_id: 응모권으로 던졌을 때(설정으로 켤 때) 쓴 응모권

Revision ID: f7c2d9b4a6e1
Revises: e5a9c3f7b1d2
Create Date: 2026-12-08 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f7c2d9b4a6e1'
down_revision: Union[str, Sequence[str], None] = 'e5a9c3f7b1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_ORDER = ("raffle_entry", "kuji_draw", "store_purchase", "store_funding", "shipping_fee")
OLD_SOURCES = ("raffle", "store", "kuji", "lightning", "idea_contest")
OLD_REASONS = ("store_purchase", "admin_grant", "raffle_consolation", "avatar_purchase", "withdrawal",
               "store_discount", "store_discount_refund", "kuji_prize", "storage_convert", "attendance",
               "lightning_entry", "lightning_prize", "idea_contest_prize")
OLD_KINDS = ("first_purchase", "referral", "signup_event", "store_purchase", "idea_contest", "storage_convert",
             "review_photo", "attendance", "lightning")
TIERS = ("SS", "S", "A", "B", "C")
REWARD_KINDS = ("point", "ticket", "goods")


def _alter(table, column, old, new, name):
    op.alter_column(table, column, existing_type=sa.Enum(*old, name=name), type_=sa.Enum(*new, name=name), existing_nullable=False)


def upgrade() -> None:
    _alter("payments", "order_type", OLD_ORDER, OLD_ORDER + ("fishing_cast",), "payment_order_type")
    _alter("storage_items", "source", OLD_SOURCES, OLD_SOURCES + ("fishing",), "storage_source")
    _alter("point_transactions", "reason", OLD_REASONS, OLD_REASONS + ("fishing_entry", "fishing_prize"), "point_transaction_reason")
    _alter("free_tickets", "kind", OLD_KINDS, OLD_KINDS + ("fishing",), "free_ticket_kind")

    op.create_table(
        "fishing_tiers",
        sa.Column("tier", sa.Enum(*TIERS, name="fishing_tier"), primary_key=True),
        sa.Column("fish_name", sa.String(50), nullable=False),
        sa.Column("reward_kind", sa.Enum(*REWARD_KINDS, name="fishing_reward_kind"), nullable=False),
        sa.Column("reward_amount", sa.Integer(), nullable=False),
        sa.Column("catalog_item_id", sa.Integer(), sa.ForeignKey("inventory_items.item_id"), nullable=True),
        sa.Column("reward_name", sa.String(200), nullable=False),
        sa.Column("reward_image_url", sa.String(500), nullable=True),
        sa.Column("weight_ppm", sa.Integer(), nullable=False),
        sa.Column("season_stock", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "fishing_casts",
        sa.Column("cast_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("payment_id", sa.String(64), sa.ForeignKey("payments.payment_id"), nullable=True),
        sa.Column("pay_method", sa.Enum("card", "point", "ticket", name="fishing_pay_method"), nullable=False),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("tier", sa.Enum(*TIERS, name="fishing_tier"), nullable=False),
        sa.Column("fish_name", sa.String(50), nullable=False),
        sa.Column("reward_kind", sa.Enum(*REWARD_KINDS, name="fishing_reward_kind"), nullable=False),
        sa.Column("reward_amount", sa.Integer(), nullable=False),
        sa.Column("reward_name", sa.String(200), nullable=False),
        sa.Column("reward_image_url", sa.String(500), nullable=True),
        sa.Column("catalog_item_id", sa.Integer(), sa.ForeignKey("inventory_items.item_id"), nullable=True),
        sa.Column("storage_item_id", sa.Integer(), sa.ForeignKey("storage_items.storage_item_id"), nullable=True),
        sa.Column("tease", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("pity", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("revealed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("uq_fishing_casts_idempotency_key", "fishing_casts", ["idempotency_key"], unique=True)
    op.create_index("ix_fishing_casts_user_id", "fishing_casts", ["user_id"])
    op.create_index("ix_fishing_casts_payment_id", "fishing_casts", ["payment_id"])
    op.create_index("ix_fishing_casts_created_at", "fishing_casts", ["created_at"])

    op.add_column("free_tickets", sa.Column("fishing_cast_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_free_tickets_fishing_cast_id", "free_tickets", "fishing_casts", ["fishing_cast_id"], ["cast_id"])


def downgrade() -> None:
    op.drop_constraint("fk_free_tickets_fishing_cast_id", "free_tickets", type_="foreignkey")
    op.drop_column("free_tickets", "fishing_cast_id")
    op.drop_table("fishing_casts")
    op.drop_table("fishing_tiers")
    _alter("free_tickets", "kind", OLD_KINDS + ("fishing",), OLD_KINDS, "free_ticket_kind")
    _alter("point_transactions", "reason", OLD_REASONS + ("fishing_entry", "fishing_prize"), OLD_REASONS, "point_transaction_reason")
    _alter("storage_items", "source", OLD_SOURCES + ("fishing",), OLD_SOURCES, "storage_source")
    _alter("payments", "order_type", OLD_ORDER + ("fishing_cast",), OLD_ORDER, "payment_order_type")
