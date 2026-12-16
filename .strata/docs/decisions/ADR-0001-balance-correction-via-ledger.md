# ADR-0001: Correct account balances with a ledger transaction, not a balance write

- **Status:** accepted
- **Date:** 2026-12-04

## Context and Problem Statement

Account balances are derived from settled, completed transactions in the `account_balances` materialized view. `AccountFormDialog` states that balance is read-only from the API. Users need a way to correct a balance that drifted from the bank or statement, for example after missing history.

## Considered Options

1. **Correcting transaction (chosen).** Post one INCOME (increase) or EXPENSE (decrease) for the difference, in a tenant category bucketed as `NON_OPERATING_ADJUSTMENT`. Pro: the ledger stays the single balance authority and every correction is auditable in Transactions. Con: a correction shows up as a transaction, and the two correction categories are created on first use.
2. **Direct balance override** stored on the account and applied in the materialized view. Pro: simplest for the user. Con: creates a second balance authority, which the design docs (`ARCHITECTURE.md` §3.5, NF-06) reject, and needs a view change and migration.
3. **Opening-balance transaction dated at `opened_at`.** Pro: a natural fit for incomplete history. Con: it only helps when the account has no history, so it does not cover drift.
4. **Reuse default income/expense categories.** Pro: no new bucket. Con: corrections count as spending and distort reports.

Spending exclusion: the spending aggregate counts `EXPENSE` by kind, so a decrease would inflate spending. Options were a new bucket with report filters (chosen) or accepting the distortion.

## Decision

Use option 1. Add `CashflowBucket.NON_OPERATING_ADJUSTMENT` (migration `v9e0f1a2b3c4`). Exclude it from:

- the SQL spending aggregate (`TransactionsRepository.aggregate_spending`),
- frame-based cash-flow and trends (`ReportService._load_transactions`, via `exclude_balance_adjustments`),
- the waterfall (`classify_transaction_bucket` maps it to the internal bucket).

Expose `POST /api/v1/accounts/{account_id}/balance-adjustments`, implemented by `BalanceAdjustmentService`.

## Consequences

- **Costs:** a Postgres enum migration. Downgrade is a no-op because Postgres cannot drop enum values in place. Category names must pass the DTO tag rule (letters, digits, `-`, `_`, spaces), so parentheses are not allowed.
- **Costs:** the correction categories are created by find-or-create inside the service. Two concurrent first-time corrections could create duplicate names. A unique constraint on `(owner_id, name, category_kind)` would close this and is not added yet.
- **Costs:** `_load_transactions` is also used by export, so exports now omit correction transactions.
- **Benefit:** no second balance authority, so reconciliation rules stay intact.
- Live-database tests for the new SQL filter were not run in this change. The filter is covered by a compile-level unit test.
