"""Backfill legacy external-IdP auth rows to self-hosted ``local`` identity.

Revision ID: t7c8d9e0f1a2
Revises: s6b7c8d9e0f1
Create Date: 2026-12-02 16:00:00.000000

Identity is now self-hosted: password users and Google OAuth profiles both use
``auth_provider='local'``. Legacy rows without a password were IdP-managed; they
become passwordless Google profiles so they can sign in again with the same email.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "t7c8d9e0f1a2"
down_revision: str | Sequence[str] | None = "s6b7c8d9e0f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA_NAME = "papita_transactions"
TABLE_NAME = "users"
_USERS = f"{SCHEMA_NAME}.{TABLE_NAME}"


def upgrade() -> None:
    """Backfill legacy auth rows and refresh column comments."""
    op.execute(
        sa.text(
            f"UPDATE {_USERS} SET provider_type = 'google' "
            "WHERE auth_provider <> 'local' AND password IS NULL AND provider_type = 'email'"
        )
    )
    op.execute(sa.text(f"UPDATE {_USERS} SET auth_provider = 'local' WHERE auth_provider <> 'local'"))
    op.alter_column(
        TABLE_NAME,
        "auth_provider",
        existing_type=sa.String(length=32),
        existing_nullable=False,
        existing_server_default=sa.text("'local'"),
        comment="Identity authority: local (password and/or Google OAuth)",
        schema=SCHEMA_NAME,
    )
    op.alter_column(
        TABLE_NAME,
        "id",
        existing_type=sa.Uuid(),
        existing_nullable=False,
        comment="User id (JWT sub)",
        schema=SCHEMA_NAME,
    )


def downgrade() -> None:
    """Restore previous column comments (data backfill is not reversible)."""
    op.alter_column(
        TABLE_NAME,
        "auth_provider",
        existing_type=sa.String(length=32),
        existing_nullable=False,
        existing_server_default=sa.text("'local'"),
        comment="Identity authority: local | legacy supabase",
        schema=SCHEMA_NAME,
    )
    op.alter_column(
        TABLE_NAME,
        "id",
        existing_type=sa.Uuid(),
        existing_nullable=False,
        comment="Supabase Auth user id (auth.users.id / JWT sub)",
        schema=SCHEMA_NAME,
    )
