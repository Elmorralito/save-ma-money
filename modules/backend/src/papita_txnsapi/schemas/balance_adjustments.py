"""Balance correction request/response schemas (``POST /accounts/{id}/balance-adjustments``).

Kept out of ``schemas/accounts.py`` because it returns ``TransactionResponse``, and
``schemas/transactions.py`` already imports from the accounts module.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field

from papita_txnsapi.config.settings import MAX_DESCRIPTION_LENGTH
from papita_txnsapi.schemas.transactions import TransactionResponse


class BalanceAdjustmentCreate(BaseModel):
    """Request body for ``POST /accounts/{account_id}/balance-adjustments``.

    Attributes:
        target_balance: Desired balance in the account's currency. Negative values are
            allowed for liability and credit accounts.
        description: Note stored on the correcting transaction.
    """

    model_config = ConfigDict(extra="forbid")

    target_balance: float = Field(allow_inf_nan=False)
    description: str = Field(default="Balance correction", max_length=MAX_DESCRIPTION_LENGTH)


class BalanceAdjustmentResponse(BaseModel):
    """Result of a balance correction.

    Attributes:
        account_id: Account whose balance was checked or corrected.
        previous_balance: Balance before the correction.
        target_balance: Balance the caller requested.
        adjustment_amount: Signed change applied; ``0`` when already at target.
        currency: Account currency.
        new_balance: Balance after the correction.
        transaction: Posted correcting transaction, or ``None`` when no change was needed.
    """

    account_id: uuid.UUID
    previous_balance: float
    target_balance: float
    adjustment_amount: float
    currency: str
    new_balance: float
    transaction: TransactionResponse | None = None
