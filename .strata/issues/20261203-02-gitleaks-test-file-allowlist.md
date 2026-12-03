---
id: 20261203-02
type: chore
status: open
severity: low
area: ci
created: 2026-12-03
---

# Narrow the gitleaks allowlist for `test_oauth_pkce_routes.py`

**What:** `.gitleaks.toml` allowlists the whole file `modules/backend/tests/api/test_oauth_pkce_routes.py`
by path. The fake PKCE verifiers it was added for are already covered by value regexes
(`pkce-verifier-0123456789abcdef`, `test-pkce-verifier-placeholder`). Drop the path entry and confirm the
gitleaks workflow stays green (add value regexes for any remaining fixture hits).

**Why:** A path allowlist hides any real secret accidentally pasted into that file later.

**Context:** Found during the 2026-12-03 security audit; not changed then because gitleaks was not
available locally to prove the scan stays clean.
