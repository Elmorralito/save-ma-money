# pylint: disable=C0103
"""Partial index for the hourly Gmail ingestion scan.

Revision ID: u8d9e0f1a2b3
Revises: t7c8d9e0f1a2
Create Date: 2026-12-02 17:46:00.000000+00:00

The worker selects connections that are active, enabled, have Gmail access on,
and store a refresh token. A partial index matches that predicate.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "u8d9e0f1a2b3"
down_revision: Union[str, None] = "t7c8d9e0f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCHEMA = "papita_transactions"
_TABLE = "ingestion_connections"
_INDEX = "ix_ingestion_connections_gmail_hourly"
_PREDICATE = (
    "active IS TRUE AND deleted_at IS NULL AND enabled IS TRUE "
    "AND gmail_access_enabled IS TRUE AND gmail_refresh_token_enc IS NOT NULL"
)


def upgrade() -> None:
    """Index the hourly due-connection scan."""
    op.create_index(
        _INDEX,
        _TABLE,
        ["provider", "flow_name", "owner_id"],
        unique=False,
        schema=_SCHEMA,
        postgresql_where=sa.text(_PREDICATE),
    )


def downgrade() -> None:
    """Drop the hourly due-connection index."""
    op.drop_index(_INDEX, table_name=_TABLE, schema=_SCHEMA)
