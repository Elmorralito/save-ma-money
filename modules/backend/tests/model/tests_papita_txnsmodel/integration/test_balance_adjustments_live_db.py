"""Live-DB test for balance corrections (ledger adjustment transaction + report exclusion)."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from papita_txnsmodel.access.accounts.dto import AccountsDTO
from papita_txnsmodel.access.users.dto import UsersDTO
from papita_txnsmodel.model.enums import AccountKind, CashflowBucket, LedgerSide, TransactionKind
from papita_txnsmodel.services.accounts import AccountsService
from papita_txnsmodel.services.balance_adjustments import (
    DECREASE_CATEGORY_NAME,
    INCREASE_CATEGORY_NAME,
    BalanceAdjustmentService,
)
from papita_txnsmodel.services.categories import CategoriesService
from papita_txnsmodel.services.transactions import TransactionsService

from .conftest import requires_postgres

_VALID_PASSWORD = "Password1!"


def _user(user_id: uuid.UUID) -> UsersDTO:
    return UsersDTO(
        id=user_id,
        username="ppt041_user_a",
        email="ppt041_user_a@example.local",
        password=_VALID_PASSWORD,
        auth_provider="local",
    )


def _wired_services(connector) -> tuple[AccountsService, TransactionsService, BalanceAdjustmentService]:
    """Mirror ``papita_txnsapi.dependencies.services`` wiring."""
    accounts = AccountsService.model_validate({"connector": connector})
    categories = CategoriesService.model_validate({"connector": connector})
    transactions = TransactionsService.model_validate({"connector": connector}).load_link_services(
        {
            "from_account_id": accounts,
            "to_account_id": accounts,
            "category_id": categories,
        }
    )
    adjustments = BalanceAdjustmentService(
        accounts_service=transactions.accounts_service,
        categories_service=transactions.categories_service,
        transactions_service=transactions,
    )
    return accounts, transactions, adjustments


def _category_id(transaction) -> uuid.UUID:
    """Return the category UUID whether the DTO holds an id or a linked ``CategoriesDTO``."""
    category = transaction.category_id
    return getattr(category, "id", category)


def _cleanup(engine, *, account_id: uuid.UUID) -> None:
    """Remove the scratch account and the transactions that reference it."""
    with engine.connect() as conn:
        conn.execute(
            text("DELETE FROM papita_transactions.transactions WHERE from_account_id = :id OR to_account_id = :id"),
            {"id": str(account_id)},
        )
        conn.execute(text("DELETE FROM papita_transactions.accounts WHERE id = :id"), {"id": str(account_id)})
        conn.commit()


@requires_postgres
class TestLiveDbBalanceAdjustments:
    """End-to-end correction flow against PostgreSQL (migration enum value included)."""

    def test_increase_decrease_noop_and_report_exclusion(
        self, postgres_connector, ensure_integration_users, integration_owner_ids
    ):
        """Corrections move the materialized balance, reuse categories, and stay out of spending."""
        owner = _user(integration_owner_ids["user_a"])
        accounts, transactions, adjustments = _wired_services(postgres_connector)

        account, _ = accounts.create_account(
            obj=AccountsDTO(
                name=f"Adjust live {uuid.uuid4().hex[:8]}",
                description="balance adjustment live test",
                owner_id=owner.id,
                account_kind=AccountKind.OTHER_ASSET,
                ledger_side=LedgerSide.ASSET,
            ),
            owner=owner,
        )
        assert account.id is not None

        try:
            increase = adjustments.adjust_to_target(owner=owner, account_id=account.id, target_balance=100.0)
            assert increase.adjustment_amount == 100.0
            assert increase.new_balance == 100.0
            assert increase.transaction is not None
            assert increase.transaction.transaction_kind == TransactionKind.INCOME

            decrease = adjustments.adjust_to_target(owner=owner, account_id=account.id, target_balance=40.0)
            assert decrease.previous_balance == 100.0
            assert decrease.adjustment_amount == -60.0
            assert decrease.new_balance == 40.0
            assert decrease.transaction is not None
            assert decrease.transaction.transaction_kind == TransactionKind.EXPENSE

            noop = adjustments.adjust_to_target(owner=owner, account_id=account.id, target_balance=40.0)
            assert noop.transaction is None
            assert noop.new_balance == 40.0

            # Second increase must reuse the category created by the first one.
            again = adjustments.adjust_to_target(owner=owner, account_id=account.id, target_balance=50.0)
            assert again.transaction is not None
            assert _category_id(again.transaction) == _category_id(increase.transaction)

            with postgres_connector.engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT name, cashflow_bucket::text FROM papita_transactions.categories "
                        "WHERE owner_id = :owner AND name IN (:inc, :dec)"
                    ),
                    {"owner": str(owner.id), "inc": INCREASE_CATEGORY_NAME, "dec": DECREASE_CATEGORY_NAME},
                ).all()
            assert sorted(r[0] for r in rows) == [DECREASE_CATEGORY_NAME, INCREASE_CATEGORY_NAME]
            assert {r[1] for r in rows} == {CashflowBucket.NON_OPERATING_ADJUSTMENT.value}

            spending = transactions.aggregate_spending(owner=owner, account_id=account.id)
            assert float(spending.get("total_expenses", 0.0) or 0.0) == 0.0
            assert float(spending.get("total_income", 0.0) or 0.0) == 0.0
        finally:
            _cleanup(postgres_connector.engine, account_id=account.id)

    def test_soft_deleted_correction_category_is_revived(
        self, postgres_connector, ensure_integration_users, integration_owner_ids
    ):
        """A user-deleted correction category is reactivated instead of violating the unique key."""
        owner = _user(integration_owner_ids["user_a"])
        accounts, _, adjustments = _wired_services(postgres_connector)

        account, _ = accounts.create_account(
            obj=AccountsDTO(
                name=f"Adjust revive {uuid.uuid4().hex[:8]}",
                description="balance adjustment live test",
                owner_id=owner.id,
                account_kind=AccountKind.OTHER_ASSET,
                ledger_side=LedgerSide.ASSET,
            ),
            owner=owner,
        )
        assert account.id is not None

        try:
            first = adjustments.adjust_to_target(owner=owner, account_id=account.id, target_balance=10.0)
            assert first.transaction is not None
            with postgres_connector.engine.connect() as conn:
                conn.execute(
                    text("UPDATE papita_transactions.categories SET active = false, deleted_at = NOW() WHERE id = :id"),
                    {"id": str(_category_id(first.transaction))},
                )
                conn.commit()

            second = adjustments.adjust_to_target(owner=owner, account_id=account.id, target_balance=25.0)
            assert second.new_balance == 25.0
            assert second.transaction is not None
            assert _category_id(second.transaction) == _category_id(first.transaction)
            with postgres_connector.engine.connect() as conn:
                active = conn.execute(
                    text("SELECT active FROM papita_transactions.categories WHERE id = :id"),
                    {"id": str(_category_id(first.transaction))},
                ).scalar_one()
            assert active is True
        finally:
            _cleanup(postgres_connector.engine, account_id=account.id)
