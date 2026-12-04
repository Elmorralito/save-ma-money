# pylint: disable=C0103
"""Add NON_OPERATING_ADJUSTMENT to cashflow_bucket enum for balance corrections.

Revision ID: v9e0f1a2b3c4
Revises: u8d9e0f1a2b3
Create Date: 2026-12-04 10:00:00.000000+00:00

Balance corrections post a single INCOME/EXPENSE transaction on a category bucketed as
``NON_OPERATING_ADJUSTMENT``. Report paths exclude that bucket so corrections do not
inflate spending or operating cashflow.

Downgrade is a no-op: PostgreSQL cannot drop a value from an enum type in place. Rows
using the value must be re-bucketed before any manual enum rebuild.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "v9e0f1a2b3c4"
down_revision: Union[str, None] = "u8d9e0f1a2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SCHEMA = "papita_transactions"


def upgrade() -> None:
    """Append ``NON_OPERATING_ADJUSTMENT`` to the ``cashflow_bucket`` enum."""
    op.execute(f"ALTER TYPE {_SCHEMA}.cashflow_bucket ADD VALUE IF NOT EXISTS 'NON_OPERATING_ADJUSTMENT'")


def downgrade() -> None:
    """No-op; PostgreSQL does not support removing enum values in place."""
