"""AXON v3 baseline schema (SQLite -> PostgreSQL 16 + TimescaleDB ready).

Revision ID: 0001_axon_v3_baseline
Revises:
Create Date: 2026-12-06
"""
from alembic import op
from database.db import Base
import database.models  # noqa: F401

revision = "0001_axon_v3_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
