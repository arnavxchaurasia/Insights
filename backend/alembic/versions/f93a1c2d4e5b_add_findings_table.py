"""add findings table

Revision ID: f93a1c2d4e5b
Revises: 59f9e50559cb
Create Date: 2026-12-01 10:59:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f93a1c2d4e5b"
down_revision: str | Sequence[str] | None = "59f9e50559cb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "findings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("theme", sa.String(length=120), nullable=False),
        sa.Column("sector", sa.String(length=80), nullable=False),
        sa.Column("direction", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("significance_score", sa.Float(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("contradiction_count", sa.Integer(), nullable=False),
        sa.Column("contradictions_json", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("affected_tickers_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_findings_sector"), "findings", ["sector"], unique=False)
    op.create_index(
        op.f("ix_findings_significance_score"),
        "findings",
        ["significance_score"],
        unique=False,
    )
    op.create_index(op.f("ix_findings_status"), "findings", ["status"], unique=False)
    op.create_index(op.f("ix_findings_theme"), "findings", ["theme"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_findings_theme"), table_name="findings")
    op.drop_index(op.f("ix_findings_status"), table_name="findings")
    op.drop_index(op.f("ix_findings_significance_score"), table_name="findings")
    op.drop_index(op.f("ix_findings_sector"), table_name="findings")
    op.drop_table("findings")
