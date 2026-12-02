"""add market_ticks table

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-02 22:37:30.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_ticks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=30), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("asset_class", sa.String(length=30), nullable=False),
        sa.Column("region", sa.String(length=20), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("change_pct", sa.Float(), nullable=True),
        sa.Column("source_name", sa.String(length=120), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("symbol", "trade_date", name="uq_market_ticks_sym_date"),
    )
    op.create_index(
        op.f("ix_market_ticks_asset_class"), "market_ticks", ["asset_class"], unique=False
    )
    op.create_index(op.f("ix_market_ticks_symbol"), "market_ticks", ["symbol"], unique=False)
    op.create_index(
        op.f("ix_market_ticks_trade_date"), "market_ticks", ["trade_date"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_market_ticks_trade_date"), table_name="market_ticks")
    op.drop_index(op.f("ix_market_ticks_symbol"), table_name="market_ticks")
    op.drop_index(op.f("ix_market_ticks_asset_class"), table_name="market_ticks")
    op.drop_table("market_ticks")
