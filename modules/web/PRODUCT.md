# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users are members of a household who track personal and shared money in one place. Each household member signs in with their own account and owns their own data. Shared household visibility across accounts is not yet decided (see Capabilities and Constraints).

The product is also the owner's own tool for tracking personal finances. Other audiences (small businesses, outside users) are not part of the current scope.

## Product Purpose

Save Ma Money is a personal and household financial ledger. It records accounts, categories, transactions, transfers, and scheduled movements, then turns them into cashflow reports, payment-due reminders, and projections.

The goal is auditable, tenant-isolated finance data: the user can trust the numbers, see where they came from, and change them without losing history.

## Positioning

Money data is treated as structured domain data, not spreadsheets or loose bank exports. Balances, reports, and dues are derived from one ledger, so the same transaction cannot show different totals on different screens. Edits and deletions keep an audit trail (soft delete, no silent overwrite).

## Operating Context

- Used as a working tool for regular entry and review of transactions, accounts, and payment dues, not as a marketing or discovery surface.
- Data arrives from manual entry today. Email-based transaction ingestion (Gmail) is in progress and is not yet a user-facing workflow.
- Users switch between English and Spanish (Colombia) in the UI.

## Capabilities and Constraints

- Current surfaces: accounts and account detail, categories, transactions, movements (immediate or pending, with execute and cancel), spending and cashflow reports, payment dues with a "Due soon" dashboard panel, and a contextual AI assistant drawer.
- Balances, ledger math, and tenant-ownership rules live in the API and model layers (`papita_txnsapi` / `papita_txnsmodel`). The web app is presentation-only and must not reimplement them in TypeScript.
- Authentication is self-hosted. **Google sign-in is the household default.** Email/password register and login exist on the API but stay off unless `PASSWORD_AUTH_ENABLED=true` (smoke/e2e and explicit local ops); the SPA mirrors that with `VITE_PASSWORD_AUTH_ENABLED=true`. Sessions use HttpOnly cookies (and optional in-memory bearer for password login); the SPA never persists tokens in `localStorage`.
- Transaction split (v4) and budgets are deferred and not exposed in the UI.
- Password reset, magic links, and email or push reminders for payment dues are deferred.
- Undecided: whether household members can see each other's accounts or transactions, or only their own. Future work must not assume either.
- Undecided: the primary UI language. Both `en_US` and `es_CO` ship today.

## Brand Commitments

- Product name: **Save Ma Money** (repository name and public tagline).
- Tagline: "Broke but planning."
- Personality: calm, auditable, trustworthy, crisp, utilitarian.
- Open: the in-app title still defaults to "Papita" (`VITE_APP_TITLE`). Renaming it to Save Ma Money is a product decision, not yet made.

## Evidence on Hand

- Brand image: `modules/web/public/save-ma-money-brand.png` (also `docs/save-ma-money-brand.png`); favicon and Apple touch icon in `modules/web/public/`.
- Brand brief and screenshots: `docs/share1.png`, `docs/share2.png`, `docs/tracker.png`.
- No customer testimonials, case studies, pricing, or benchmarks exist. Future work must not invent them.

## Product Principles

- The ledger is the source of truth. Every balance, report, and due must be derivable from it.
- Money changes are auditable: prefer soft delete and visible history over silent overwrite.
- Each user's financial data is isolated from other users' by default.
- The web app presents domain results and never recomputes them.
- Figures must reconcile. Errors should be visible and specific, never hidden or rounded away.

## Accessibility & Inclusion

- Target: WCAG 2.1 AA for MVP flows (login, register, dashboard, accounts, categories, transactions, movements, reports, payment dues).
- Keyboard-operable controls, labelled form fields, and visible focus.
