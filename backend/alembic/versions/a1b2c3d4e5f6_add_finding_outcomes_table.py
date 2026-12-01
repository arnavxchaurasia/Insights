"""add finding_outcomes table

Revision ID: a1b2c3d4e5f6
Revises: f93a1c2d4e5b
Create Date: 2026-12-01 19:48:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "f93a1c2d4e5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "finding_outcomes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("finding_id", sa.Integer(), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("ticker", sa.String(length=30), nullable=False),
        sa.Column("return_pct", sa.Float(), nullable=False),
        sa.Column("benchmark_return_pct", sa.Float(), nullable=False),
        sa.Column("alpha_pct", sa.Float(), nullable=False),
        sa.Column("hit", sa.Boolean(), nullable=False),
        sa.Column("captured_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["finding_id"], ["findings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_finding_outcomes_finding_id"), "finding_outcomes", ["finding_id"], unique=False
    )
    op.create_index(
        op.f("ix_finding_outcomes_horizon_days"),
        "finding_outcomes",
        ["horizon_days"],
        unique=False,
    )
    op.create_index(
        op.f("ix_finding_outcomes_ticker"), "finding_outcomes", ["ticker"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_finding_outcomes_ticker"), table_name="finding_outcomes")
    op.drop_index(op.f("ix_finding_outcomes_horizon_days"), table_name="finding_outcomes")
    op.drop_index(op.f("ix_finding_outcomes_finding_id"), table_name="finding_outcomes")
    op.drop_table("finding_outcomes")
