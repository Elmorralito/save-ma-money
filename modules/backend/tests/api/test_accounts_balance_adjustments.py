"""Route tests for ``POST /api/v1/accounts/{account_id}/balance-adjustments``."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from auth_helpers import make_user
from fastapi.testclient import TestClient

from papita_txnsapi.dependencies.auth import get_current_owner
from papita_txnsapi.dependencies.services import get_accounts_service, get_balance_adjustment_service
from papita_txnsapi.main import create_app
from papita_txnsmodel.access.accounts.dto import AccountsDTO
from papita_txnsmodel.access.transactions.dto import TransactionsDTO
from papita_txnsmodel.model.enums import AccountKind, LedgerSide, TransactionKind, TransactionStatus
from papita_txnsmodel.services.balance_adjustments import BalanceAdjustmentResult


@pytest.fixture
def adjustment_client():
    """Authenticated client with mocked accounts and balance-adjustment services."""
    app = create_app()
    owner = make_user()
    accounts_service = MagicMock()
    adjustment_service = MagicMock()
    app.dependency_overrides[get_current_owner] = lambda: owner
    app.dependency_overrides[get_accounts_service] = lambda: accounts_service
    app.dependency_overrides[get_balance_adjustment_service] = lambda: adjustment_service
    yield TestClient(app), owner, accounts_service, adjustment_service
    app.dependency_overrides.clear()


def _account(owner_id: uuid.UUID) -> AccountsDTO:
    now = datetime.now(timezone.utc)
    return AccountsDTO(
        id=uuid.uuid4(),
        name="Main Checking",
        owner_id=owner_id,
        account_kind=AccountKind.CHECKING,
        ledger_side=LedgerSide.ASSET,
        currency="COP",
        created_at=now,
        updated_at=now,
    )


def _posted_transaction(owner_id: uuid.UUID, account_id: uuid.UUID) -> TransactionsDTO:
    return TransactionsDTO(
        owner_id=owner_id,
        transaction_kind=TransactionKind.INCOME,
        amount=50.0,
        currency="COP",
        to_account_id=account_id,
        category_id=uuid.uuid4(),
        description="Balance correction",
        status=TransactionStatus.COMPLETED,
    )


def test_unknown_account_returns_404(adjustment_client) -> None:
    """Accounts outside the tenant 404 before any adjustment is attempted."""
    client, _owner, accounts_service, adjustment_service = adjustment_client
    accounts_service.get.return_value = None

    response = client.post(
        f"/api/v1/accounts/{uuid.uuid4()}/balance-adjustments",
        json={"target_balance": 500},
    )

    assert response.status_code == 404
    adjustment_service.adjust_to_target.assert_not_called()


def test_adjustment_returns_posted_transaction(adjustment_client) -> None:
    """A correction returns previous and new balances plus the posted transaction."""
    client, owner, accounts_service, adjustment_service = adjustment_client
    account = _account(owner.id)
    accounts_service.get.return_value = account
    adjustment_service.adjust_to_target.return_value = BalanceAdjustmentResult(
        account_id=account.id,
        previous_balance=100.0,
        target_balance=150.0,
        adjustment_amount=50.0,
        currency="COP",
        transaction=_posted_transaction(owner.id, account.id),
        new_balance=150.0,
    )

    response = client.post(
        f"/api/v1/accounts/{account.id}/balance-adjustments",
        json={"target_balance": 150, "description": "Balance correction"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["previous_balance"] == 100.0
    assert payload["new_balance"] == 150.0
    assert payload["adjustment_amount"] == 50.0
    assert payload["currency"] == "COP"
    assert payload["transaction"]["amount"] == 50.0
    adjustment_service.adjust_to_target.assert_called_once()
    assert adjustment_service.adjust_to_target.call_args.kwargs["target_balance"] == 150


def test_no_op_returns_null_transaction(adjustment_client) -> None:
    """Already-at-target requests succeed without a transaction."""
    client, owner, accounts_service, adjustment_service = adjustment_client
    account = _account(owner.id)
    accounts_service.get.return_value = account
    adjustment_service.adjust_to_target.return_value = BalanceAdjustmentResult(
        account_id=account.id,
        previous_balance=100.0,
        target_balance=100.0,
        adjustment_amount=0.0,
        currency="COP",
        transaction=None,
        new_balance=100.0,
    )

    response = client.post(
        f"/api/v1/accounts/{account.id}/balance-adjustments",
        json={"target_balance": 100},
    )

    assert response.status_code == 200
    assert response.json()["transaction"] is None
    assert response.json()["adjustment_amount"] == 0.0


def test_domain_rule_violation_returns_422(adjustment_client) -> None:
    """Service ValueErrors (for example an inactive account) map to 422 with the message."""
    client, owner, accounts_service, adjustment_service = adjustment_client
    account = _account(owner.id)
    accounts_service.get.return_value = account
    adjustment_service.adjust_to_target.side_effect = ValueError("Balance cannot be corrected on an inactive account.")

    response = client.post(
        f"/api/v1/accounts/{account.id}/balance-adjustments",
        json={"target_balance": 10},
    )

    assert response.status_code == 422
    assert "inactive" in response.json()["detail"]


def test_extra_fields_are_rejected(adjustment_client) -> None:
    """The request body forbids unknown keys so balance writes cannot smuggle fields."""
    client, owner, accounts_service, _adjustment_service = adjustment_client
    accounts_service.get.return_value = _account(owner.id)

    response = client.post(
        f"/api/v1/accounts/{uuid.uuid4()}/balance-adjustments",
        json={"target_balance": 10, "balance": 999},
    )

    assert response.status_code == 422
