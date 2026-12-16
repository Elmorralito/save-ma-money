"""Unit tests for balance correction posting and its report exclusion (no database)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from papita_txnsmodel.access.categories.dto import CategoriesDTO
from papita_txnsmodel.access.transactions.dto import TransactionsDTO
from papita_txnsmodel.access.transactions.query_filters import (
    TransactionListFilterSpec,
    build_transaction_list_filters,
)
from papita_txnsmodel.model.enums import CashflowBucket, CategoryKind, TransactionKind, TransactionStatus
from papita_txnsmodel.services.balance_adjustments import (
    DECREASE_CATEGORY_NAME,
    INCREASE_CATEGORY_NAME,
    BalanceAdjustmentService,
)
from papita_txnsmodel.services.report_common import INTERNAL_BUCKET, classify_transaction_bucket


class _FakeAccounts:
    """Minimal ``AccountsService`` double for balance and account lookups."""

    def __init__(self, *, account: Any, balance: float | None) -> None:
        self._account = account
        self._balance = balance

    def get(self, *, obj: uuid.UUID, owner: Any) -> Any:
        return self._account if self._account is not None and self._account.id == obj else None

    def get_balance(self, *, owner: Any, account_id: uuid.UUID) -> Any:
        if self._balance is None:
            return None
        return SimpleNamespace(balance=self._balance)


class _FakeCategories:
    """Minimal ``CategoriesService`` double that records created categories."""

    dto_type = CategoriesDTO

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []

    def get_tenant_categories_by_name(self, **kwargs: Any) -> pd.DataFrame:
        return pd.DataFrame([])

    def create(self, *, obj: dict[str, Any], owner: Any = None, **kwargs: Any) -> CategoriesDTO:
        self.created.append(obj)
        return CategoriesDTO.model_validate({**obj, "id": uuid.uuid4()})


class _FakeTransactions:
    """Minimal ``TransactionsService`` double that records posted transactions and refreshes."""

    dto_type = TransactionsDTO

    def __init__(self) -> None:
        self.created: list[TransactionsDTO] = []
        self.refresh_calls = 0

    def create(self, *, obj: TransactionsDTO, owner: Any = None, **kwargs: Any) -> TransactionsDTO:
        self.created.append(obj)
        return obj

    def refresh_balance_views(self, **kwargs: Any) -> None:
        self.refresh_calls += 1


def _owner() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4())


def _account(*, active: bool = True, currency: str = "COP") -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), active=active, currency=currency, initial_value=None)


def _service(
    account: Any, balance: float | None, categories: _FakeCategories, transactions: _FakeTransactions
) -> BalanceAdjustmentService:
    # ``model_construct`` skips Pydantic instance validation so the test doubles can stand in.
    return BalanceAdjustmentService.model_construct(
        accounts_service=_FakeAccounts(account=account, balance=balance),
        categories_service=categories,
        transactions_service=transactions,
    )


def test_increase_posts_income_into_account_with_increase_category() -> None:
    """A higher target posts an INCOME to the account for the gap, in the increase category."""
    account = _account()
    categories, transactions = _FakeCategories(), _FakeTransactions()
    service = _service(account, 100.0, categories, transactions)

    result = service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=150.0)

    assert result.adjustment_amount == 50.0
    assert transactions.refresh_calls == 1
    posted = transactions.created[0]
    assert posted.transaction_kind == TransactionKind.INCOME
    assert posted.to_account_id == account.id
    assert posted.from_account_id is None
    assert posted.amount == 50.0
    assert posted.status == TransactionStatus.COMPLETED
    assert categories.created[0]["name"] == INCREASE_CATEGORY_NAME
    assert categories.created[0]["category_kind"] == CategoryKind.INCOME
    assert categories.created[0]["cashflow_bucket"] == CashflowBucket.NON_OPERATING_ADJUSTMENT


def test_decrease_posts_expense_out_of_account_with_decrease_category() -> None:
    """A lower target posts an EXPENSE from the account for the absolute gap."""
    account = _account()
    categories, transactions = _FakeCategories(), _FakeTransactions()
    service = _service(account, 100.0, categories, transactions)

    result = service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=40.0)

    assert result.adjustment_amount == -60.0
    posted = transactions.created[0]
    assert posted.transaction_kind == TransactionKind.EXPENSE
    assert posted.from_account_id == account.id
    assert posted.to_account_id is None
    assert posted.amount == 60.0
    assert categories.created[0]["name"] == DECREASE_CATEGORY_NAME
    assert categories.created[0]["category_kind"] == CategoryKind.EXPENSE


def test_negative_target_on_liability_posts_decrease() -> None:
    """Liability balances can be negative; a drop below zero is still a decrease."""
    account = _account()
    categories, transactions = _FakeCategories(), _FakeTransactions()
    service = _service(account, 10.0, categories, transactions)

    result = service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=-5.0)

    assert result.adjustment_amount == -15.0
    assert transactions.created[0].transaction_kind == TransactionKind.EXPENSE


def test_already_at_target_posts_nothing() -> None:
    """Sub-cent float noise is treated as already at target and writes no transaction."""
    account = _account()
    categories, transactions = _FakeCategories(), _FakeTransactions()
    service = _service(account, 100.0, categories, transactions)

    result = service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=100.001)

    assert result.transaction is None
    assert result.adjustment_amount == 0.0
    assert transactions.created == []
    assert categories.created == []
    assert transactions.refresh_calls == 0


def test_missing_balance_row_falls_back_to_initial_value() -> None:
    """Without a materialized row the current balance is ``initial_value`` (or zero)."""
    account = SimpleNamespace(id=uuid.uuid4(), active=True, currency="COP", initial_value=30.0)
    categories, transactions = _FakeCategories(), _FakeTransactions()
    service = _service(account, None, categories, transactions)

    result = service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=50.0)

    assert result.previous_balance == 30.0
    assert result.adjustment_amount == 20.0


def test_inactive_account_is_rejected() -> None:
    """Corrections on inactive accounts raise instead of posting."""
    account = _account(active=False)
    service = _service(account, 0.0, _FakeCategories(), _FakeTransactions())

    with pytest.raises(ValueError, match="inactive"):
        service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=10.0)


def test_unknown_account_is_rejected() -> None:
    """An account not visible to the tenant raises a not-found ValueError."""
    service = _service(_account(), 0.0, _FakeCategories(), _FakeTransactions())

    with pytest.raises(ValueError, match="not found"):
        service.adjust_to_target(owner=_owner(), account_id=uuid.uuid4(), target_balance=10.0)


@pytest.mark.parametrize("target", [float("nan"), float("inf")])
def test_non_finite_target_is_rejected(target: float) -> None:
    """NaN and infinite targets never reach the ledger."""
    account = _account()
    service = _service(account, 0.0, _FakeCategories(), _FakeTransactions())

    with pytest.raises(ValueError, match="finite"):
        service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=target)


def test_existing_category_is_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the correction category already exists, no new category is created."""
    account = _account()
    categories, transactions = _FakeCategories(), _FakeTransactions()
    existing_id = uuid.uuid4()
    monkeypatch.setattr(
        BalanceAdjustmentService,
        "_find_category",
        lambda self, **kwargs: SimpleNamespace(id=existing_id, active=True),
    )
    service = _service(account, 0.0, categories, transactions)

    service.adjust_to_target(owner=_owner(), account_id=account.id, target_balance=5.0)

    assert categories.created == []
    assert transactions.created[0].category_id == existing_id


def test_adjustment_category_is_excluded_from_report_classification() -> None:
    """Transactions in the adjustment bucket classify as internal so waterfall and variance skip them."""
    category = CategoriesDTO.model_validate(
        {
            "name": INCREASE_CATEGORY_NAME,
            "category_kind": CategoryKind.INCOME,
            "cashflow_bucket": CashflowBucket.NON_OPERATING_ADJUSTMENT,
        }
    )
    txn = TransactionsDTO(
        owner_id=uuid.uuid4(),
        transaction_kind=TransactionKind.INCOME,
        amount=50.0,
        currency="COP",
        to_account_id=uuid.uuid4(),
        category_id=category.id,
        status=TransactionStatus.COMPLETED,
    )
    result = classify_transaction_bucket(txn, {}, {category.id: category}, {})

    assert result.bucket == INTERNAL_BUCKET


def test_exclusion_filter_is_added_only_when_requested() -> None:
    """Report-style specs add the adjustment exclusion; list specs leave it out."""
    base = build_transaction_list_filters(TransactionListFilterSpec(status=TransactionStatus.COMPLETED))
    excluded = build_transaction_list_filters(
        TransactionListFilterSpec(status=TransactionStatus.COMPLETED, exclude_balance_adjustments=True)
    )

    assert len(excluded) == len(base) + 1
    sql = str(excluded[-1].compile(compile_kwargs={"literal_binds": False}))
    assert "category_id IS NULL" in sql
    assert "NOT IN" in sql
