"""Balance correction service: post one ledger transaction for the gap to a target balance.

Balances are derived from settled ledger transactions (``account_balances`` materialized view),
so a correction is a transaction rather than a direct balance write. Increases post an INCOME
into the account; decreases post an EXPENSE out of it. Both use a tenant category bucketed as
``NON_OPERATING_ADJUSTMENT`` so report paths exclude them from spending and operating cashflow.

Classes:
    BalanceAdjustmentResult: Outcome of one correction attempt.
    BalanceAdjustmentService: Computes the delta and posts the correcting transaction.
"""

from __future__ import annotations

import math
import uuid
from typing import Any, cast

import pandas as pd
from pydantic import BaseModel, ConfigDict

from papita_txnsmodel.access.accounts.dto import AccountsDTO
from papita_txnsmodel.access.categories.dto import CategoriesDTO
from papita_txnsmodel.access.transactions.dto import TransactionsDTO
from papita_txnsmodel.access.users.dto import UsersDTO
from papita_txnsmodel.model.enums import CashflowBucket, CategoryKind, TransactionKind, TransactionStatus
from papita_txnsmodel.services.accounts import AccountsService
from papita_txnsmodel.services.categories import CategoriesService
from papita_txnsmodel.services.transactions import TransactionsService
from papita_txnsmodel.utils.datautils import dataframe_row_to_mapping

# Category names double as DTO tags, which only allow letters, digits, hyphens, underscores, and spaces.
INCREASE_CATEGORY_NAME = "Balance correction increase"
DECREASE_CATEGORY_NAME = "Balance correction decrease"
DEFAULT_ADJUSTMENT_DESCRIPTION = "Balance correction"
# Sub-cent differences are float noise from the materialized view, not a real correction.
MIN_ADJUSTMENT_AMOUNT = 0.005


class BalanceAdjustmentResult(BaseModel):
    """Outcome of ``BalanceAdjustmentService.adjust_to_target``.

    Attributes:
        account_id: Account whose balance was corrected.
        previous_balance: Materialized balance before the correction.
        target_balance: Balance the caller asked for.
        adjustment_amount: Signed change applied (positive increases the balance).
        currency: Account currency.
        transaction: Posted correcting transaction, or ``None`` when already at target.
        new_balance: Materialized balance after the correction.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    account_id: uuid.UUID
    previous_balance: float
    target_balance: float
    adjustment_amount: float
    currency: str
    transaction: TransactionsDTO | None = None
    new_balance: float


class BalanceAdjustmentService(BaseModel):
    """Post a single correcting transaction so an account reaches a target balance.

    Attributes:
        accounts_service: Tenant-scoped account lookups and materialized balance reads.
        categories_service: Find-or-create for the two correction categories.
        transactions_service: Posts the correcting transaction and refreshes balance views.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    accounts_service: AccountsService
    categories_service: CategoriesService
    transactions_service: TransactionsService

    def adjust_to_target(
        self,
        *,
        owner: UsersDTO,
        account_id: uuid.UUID,
        target_balance: float,
        description: str = DEFAULT_ADJUSTMENT_DESCRIPTION,
    ) -> BalanceAdjustmentResult:
        """Post the transaction that moves ``account_id`` to ``target_balance``.

        Args:
            owner: Authenticated tenant; required for every read and write.
            account_id: Account to correct. Must belong to ``owner`` and be active.
            target_balance: Desired materialized balance, in the account's currency.
            description: Free-text note stored on the correcting transaction.

        Returns:
            ``BalanceAdjustmentResult`` with the posted transaction, or ``None`` when already at target.

        Raises:
            ValueError: When the owner is missing, the target is not finite, the account is not
                found for the tenant, or the account is inactive.
        """
        if owner is None or owner.id is None:
            raise ValueError("Balance adjustments require owner=UsersDTO with a tenant id.")
        if not math.isfinite(target_balance):
            raise ValueError("target_balance must be a finite number.")

        account = cast(AccountsDTO | None, self.accounts_service.get(obj=account_id, owner=owner))
        if account is None:
            raise ValueError("Account not found for tenant.")
        if not account.active:
            raise ValueError("Balance cannot be corrected on an inactive account.")
        if account.id is None:
            raise ValueError("Account has no persisted id.")

        previous_balance = self._current_balance(owner=owner, account=account)
        delta = round(target_balance - previous_balance, 2)
        if abs(delta) < MIN_ADJUSTMENT_AMOUNT:
            return BalanceAdjustmentResult(
                account_id=account_id,
                previous_balance=previous_balance,
                target_balance=target_balance,
                adjustment_amount=0.0,
                currency=account.currency,
                transaction=None,
                new_balance=previous_balance,
            )

        transaction = self._post_correction(
            owner=owner,
            owner_id=owner.id,
            account=account,
            delta=delta,
            description=description or DEFAULT_ADJUSTMENT_DESCRIPTION,
        )
        self.transactions_service.refresh_balance_views()
        new_balance = self._current_balance(owner=owner, account=account)
        return BalanceAdjustmentResult(
            account_id=account_id,
            previous_balance=previous_balance,
            target_balance=target_balance,
            adjustment_amount=delta,
            currency=account.currency,
            transaction=transaction,
            new_balance=new_balance,
        )

    def _current_balance(self, *, owner: UsersDTO, account: AccountsDTO) -> float:
        """Return the materialized balance, falling back to ``initial_value`` when the view has no row."""
        if account.id is None:
            return float(account.initial_value or 0.0)
        row = self.accounts_service.get_balance(owner=owner, account_id=account.id)
        if row is not None:
            return float(row.balance)
        return float(account.initial_value or 0.0)

    def _post_correction(
        self,
        *,
        owner: UsersDTO,
        owner_id: uuid.UUID,
        account: AccountsDTO,
        delta: float,
        description: str,
    ) -> TransactionsDTO:
        """Create the INCOME (increase) or EXPENSE (decrease) transaction for ``delta``."""
        is_increase = delta > 0
        category = self._ensure_category(
            owner=owner,
            name=INCREASE_CATEGORY_NAME if is_increase else DECREASE_CATEGORY_NAME,
            category_kind=CategoryKind.INCOME if is_increase else CategoryKind.EXPENSE,
        )
        dto = self.transactions_service.dto_type(
            owner_id=owner_id,
            transaction_kind=TransactionKind.INCOME if is_increase else TransactionKind.EXPENSE,
            amount=abs(delta),
            currency=account.currency,
            to_account_id=account.id if is_increase else None,
            from_account_id=None if is_increase else account.id,
            category_id=category.id,
            description=description,
            status=TransactionStatus.COMPLETED,
        )
        return self.transactions_service.create(obj=dto, owner=owner, refresh_balances=False)

    def _ensure_category(self, *, owner: UsersDTO, name: str, category_kind: CategoryKind) -> CategoriesDTO:
        """Return the tenant's correction category, creating it on first use."""
        existing = self._find_category(owner=owner, name=name, category_kind=category_kind)
        if existing is not None and existing.active:
            return existing
        if existing is not None:
            # Soft-deleted by the user: the unique (owner, name, kind) key still holds the row, so revive it.
            existing.active = True
            existing.deleted_at = None
            return cast(CategoriesDTO, self.categories_service.create(obj=existing, owner=owner, reactivate=True))
        created = self.categories_service.create(
            obj={
                "name": name,
                "category_kind": category_kind,
                "cashflow_bucket": CashflowBucket.NON_OPERATING_ADJUSTMENT,
            },
            owner=owner,
        )
        return cast(CategoriesDTO, created)

    def _find_category(self, *, owner: UsersDTO, name: str, category_kind: CategoryKind) -> CategoriesDTO | None:
        """Look up a tenant category by exact name and kind; ``None`` when absent."""
        records = self.categories_service.get_tenant_categories_by_name(
            owner=owner,
            name=name,
            category_kind=category_kind,
            include_deleted=True,
        )
        if getattr(records, "empty", True):
            return None
        return _category_from_row(records.iloc[0], cast(type[CategoriesDTO], self.categories_service.dto_type))


def _category_from_row(row: pd.Series, dto_type: type[CategoriesDTO]) -> CategoriesDTO:
    """Convert one ``get_records`` row into a ``CategoriesDTO`` (DAO or flat row)."""
    dao_type = dto_type.__dao_type__
    mapping: dict[str, Any] = dataframe_row_to_mapping(row)
    if "Categories" in mapping and isinstance(mapping["Categories"], dao_type):
        return cast(CategoriesDTO, dto_type.from_dao(mapping["Categories"]))
    if len(mapping) == 1:
        only_value = next(iter(mapping.values()))
        if isinstance(only_value, dao_type):
            return cast(CategoriesDTO, dto_type.from_dao(only_value))
    return cast(CategoriesDTO, dto_type.model_validate(mapping))
