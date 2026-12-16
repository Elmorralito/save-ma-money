---
id: 20261203-01
type: feature
status: open
severity: medium
area: modules/backend
created: 2026-12-03
---

# Gmail ingestion: move from `gmail.modify` to `gmail.readonly`

**What:** Per-user Gmail connect currently requests `gmail.modify`, used only to create and apply the
`PAPITA_PROCESSED` label (`GmailSource._ensure_processed_label` / `acknowledge`). Reading needs
`gmail.readonly`. Track processed message ids in the DB (per connection) instead of a Gmail label, then
request `gmail.readonly` in `ingestion.py` (`_GMAIL_SCOPES`) and `sources/gmail.py` (`_GMAIL_SCOPE`).

**Why:** Least privilege; `gmail.modify` is a restricted scope (verification burden, broader blast radius
if a token leaks). Existing connections hold `gmail.modify` tokens, which still satisfy `gmail.readonly`.

**Open decisions:** Alembic table/column for processed ids + retention; whether to keep the label as an
opt-in for users who want it; `_granted_gmail_scope` must accept the new scope.

**Context:** Found while reviewing the Gmail connection/permission flow (2026-12-03). The callback scope
check, worker/API client alignment, Reconnect UI and setup docs shipped in the same change.
