---
trigger: before changing auth, register, login, users password storage, Google OAuth, or JWT issuance
applies-when: modules/backend/**/auth*, modules/backend/**/security*, modules/backend/**/oauth*, model users
origin: failure
---

**Lesson:** The Papita API **owns** user management and authentication. Email/password users store Argon2 hashes; Google sign-in (OAuth 2.0 code flow + PKCE S256, verified email only) provisions passwordless profiles. Both mint HS256 JWTs (`AUTH_PROVIDER=local`, `JWT_SECRET_KEY`) delivered as Bearer tokens or the HttpOnly `papita_access_token` cookie.

Schema contract: `users.id` is the JWT `sub` (uuid5 of the username for email signup, uuid5 of `google:{sub}` for Google). `auth_provider` is always `local`; OAuth-only rows have `password IS NULL` and `provider_type='google'`. Never delete `/oauth/callback` state or `return_to` allowlist checks — they are the CSRF / open-redirect guards. Add new SPA return paths to `_SAFE_RETURN_PATHS` in `routers/v1/auth.py`.

**Hardening invariants (2026-12-03 audit):**

- Password register/login has no email-ownership check, so it is gated by `PASSWORD_AUTH_ENABLED` (default `false`; only smoke/e2e scripts opt in). While it is on, Google sign-in must refuse to open an existing row that has a password (`GoogleAccountLinkRefusedError` -> `/login?oauth_error=account_exists`); otherwise someone who pre-registers a victim's email takes over when the victim signs in with Google.
- Access JWTs carry a `sid` claim. `/auth/logout` revokes the `sid` until `session_exp` (`core/session_revocation.py`, Redis + in-process fallback); `get_current_owner` and `/auth/refresh` reject revoked sids, and tokens without `sid` are never renewed.
- With `DEBUG=false`, Settings rejects placeholder `JWT_SECRET_KEY` / `GMAIL_TOKEN_ENCRYPTION_KEY` values and requires a dedicated Gmail key. The Gmail MultiFernet keeps HKDF(JWT) and legacy SHA256(JWT) keys as decrypt-only fallbacks, so adding the dedicated key later does not strand stored tokens.
- Never log mailbox addresses or tokens; identify tenants by `owner_id`.
- User-supplied regexes (`amount_regex`) run with the `regex` package and a timeout; the validation heuristic is not sufficient on its own.
