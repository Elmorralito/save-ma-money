"""Enumeration types for the Papita Transactions v3 schema."""

from __future__ import annotations

from enum import Enum


class ProviderType(str, Enum):
    """Signup / identity channel for ``users.provider_type``.

    ``EMAIL`` is password registration. ``GOOGLE`` and ``GITHUB`` are OAuth
    channels (self-hosted Google PKCE is implemented; GitHub reserved).
    """

    EMAIL = "email"
    GOOGLE = "google"
    GITHUB = "github"

    @classmethod
    def oauth_members(cls) -> frozenset[ProviderType]:
        """Providers that complete via OAuth PKCE (not email/password)."""
        return frozenset({cls.GOOGLE, cls.GITHUB})

    def is_oauth(self) -> bool:
        """Return whether this provider uses the OAuth/SSO path."""
        return self in self.oauth_members()


class AccountKind(str, Enum):
    """Discriminator for consolidated account rows."""

    CHECKING = "CHECKING"
    SAVINGS = "SAVINGS"
    CASH = "CASH"
    INVESTMENT_BROKERAGE = "INVESTMENT_BROKERAGE"
    REAL_ESTATE = "REAL_ESTATE"
    CREDIT_CARD = "CREDIT_CARD"
    LOAN_MORTGAGE = "LOAN_MORTGAGE"
    OTHER_ASSET = "OTHER_ASSET"
    OTHER_LIABILITY = "OTHER_LIABILITY"


class LedgerSide(str, Enum):
    """Balance sheet side for an account."""

    ASSET = "ASSET"
    LIABILITY = "LIABILITY"


class InterestRateBasis(str, Enum):
    """Canonical interest rate representation."""

    NOMINAL_MONTHLY = "NOMINAL_MONTHLY"
    APY = "APY"


class CategoryKind(str, Enum):
    """Income vs expense taxonomy for categories."""

    INCOME = "INCOME"
    EXPENSE = "EXPENSE"


class CashflowBucket(str, Enum):
    """Operating Free Cashflow waterfall classification for categories (PPT-091 / #184)."""

    INCOME_FIXED = "INCOME_FIXED"
    INCOME_VARIABLE = "INCOME_VARIABLE"
    LOAN_PAYMENT = "LOAN_PAYMENT"
    FIXED_EXPENSE = "FIXED_EXPENSE"
    VARIABLE_EXPENSE = "VARIABLE_EXPENSE"
    UNEXPECTED_EXPENSE = "UNEXPECTED_EXPENSE"
    SAVINGS = "SAVINGS"
    CAPITAL_DEPLOYMENT = "CAPITAL_DEPLOYMENT"
    NON_OPERATING_INFLOW = "NON_OPERATING_INFLOW"
    # Balance corrections posted by ``BalanceAdjustmentService``; excluded from spending and cashflow.
    NON_OPERATING_ADJUSTMENT = "NON_OPERATING_ADJUSTMENT"


class TransactionKind(str, Enum):
    """Ledger transaction semantics."""

    INCOME = "INCOME"
    EXPENSE = "EXPENSE"
    TRANSFER = "TRANSFER"


class TransactionStatus(str, Enum):
    """Posting status for transactions."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class SettlementStatus(str, Enum):
    """Settlement state for ledger transactions and transfers (PPT-099 / PPT-101)."""

    SETTLED = "SETTLED"
    IN_TRANSIT = "IN_TRANSIT"


class IngestionSource(str, Enum):
    """How a posted transaction entered the ledger (PPT-078 provenance)."""

    MANUAL = "MANUAL"
    CSV = "CSV"
    EMAIL = "EMAIL"
    API = "API"


class IngestionRunStatus(str, Enum):
    """Lifecycle status for an owner-scoped ingestion run (PPT-083 / #177)."""

    STARTED = "STARTED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    PARTIAL = "PARTIAL"


class RealEstateOwnership(str, Enum):
    """Real estate ownership mode."""

    FULL = "FULL"
    PARTIAL = "PARTIAL"


class RealEstateAreaUnit(str, Enum):
    """Area measurement units for real estate accounts."""

    SQ_MT = "SQ_MT"
    SQ_FT = "SQ_FT"
    AC = "AC"
    HA = "HA"
    BLK = "BLK"
