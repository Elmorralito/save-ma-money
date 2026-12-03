# Sign in with Google (SPA)

Operator guide for **Continue with Google** on the Papita login and register pages.

The API runs the Google OAuth 2.0 authorization-code flow with PKCE (S256) directly. The SPA never holds JWTs: the button full-page navigates to the API, which sets the HttpOnly `papita_access_token` cookie when the flow completes.

| Piece     | Value                                                                                     |
| --------- | ----------------------------------------------------------------------------------------- |
| SPA start | `GET /api/v1/auth/oauth/google?follow=true&return_to=/dashboard`                          |
| Callback  | `GET /api/v1/auth/oauth/callback` → sets cookie → 302 to the allowlisted `return_to` path |
| Failure   | 302 to `/login?oauth_error=1`                                                             |
| UI        | `LoginPage` / `RegisterPage` → `OAuthProviderButtons`                                     |

Related: [`modules/web/README.md`](../README.md), [`environments/local/.env.example`](../../../environments/local/.env.example), [`modules/backend/README.md`](../../backend/README.md).

---

## Architecture

```text
Browser (:5173 Vite or :3000 nginx)
  → GET /api/v1/auth/oauth/google?follow=true      (same-origin; /api is proxied)
  → 302 accounts.google.com (PKCE challenge + state)
  → Google consent
  → 302 {origin}/api/v1/auth/oauth/callback?code=…&state=…
  → API verifies state, exchanges code + verifier, reads verified OIDC email
  → find-or-create user → sets papita_access_token → 302 /dashboard
```

Existing users are matched by email; new users are created as passwordless Google profiles. Only Google accounts with a **verified** email can sign in.

## 1. Google Cloud OAuth client

1. [Google Cloud Console](https://console.cloud.google.com/) → **APIs & Services** → **Credentials**.
2. Configure the **OAuth consent screen** if prompted (External is fine for dev).
3. **Create credentials** → **OAuth client ID** → **Web application**.
4. Add an **Authorized redirect URI** for every origin you use (must match exactly):

   | How you run the SPA   | Redirect URI                                       |
   | --------------------- | -------------------------------------------------- |
   | `make web-dev` (Vite) | `http://localhost:5173/api/v1/auth/oauth/callback` |
   | `make web-up` (nginx) | `http://localhost:3000/api/v1/auth/oauth/callback` |
   | Direct API            | `http://localhost:8000/api/v1/auth/oauth/callback` |
   | Staging / production  | `https://<spa-host>/api/v1/auth/oauth/callback`    |

5. Copy the **Client ID** and **Client Secret**.

## 2. Configure the API

In `environments/<env>/.env`:

```bash
GOOGLE_OAUTH_CLIENT_ID="…apps.googleusercontent.com"
GOOGLE_OAUTH_CLIENT_SECRET="…"
# Optional: pin the callback URI instead of deriving it from the request host.
# GOOGLE_OAUTH_REDIRECT_URI="http://localhost:5173/api/v1/auth/oauth/callback"
```

`ALLOWED_ORIGINS` must include the SPA origin(s). If your shell exports a stale value, `unset ALLOWED_ORIGINS` before `make api-up`.

When the client ID or secret is missing, `GET /api/v1/auth/oauth/google` returns **503** and the button leads to a failed sign-in.

## 3. Smoke test

```bash
unset ALLOWED_ORIGINS
make api-up
make web-dev        # http://localhost:5173
```

1. Open `/login` and click **Continue with Google**.
2. Complete consent; expect a redirect to `/dashboard`.
3. DevTools → Application → Cookies: `papita_access_token` (HttpOnly, Path `/api`). Nothing sensitive in `localStorage`.

Quick API probe:

```bash
curl -sS -D - -o /dev/null 'http://localhost:5173/api/v1/auth/oauth/google?follow=true'
```

Expect **302** to `accounts.google.com/o/oauth2/v2/auth?…code_challenge_method=S256…`.

## Troubleshooting

| Symptom                         | Likely cause                                         | Fix                                                                  |
| ------------------------------- | ---------------------------------------------------- | -------------------------------------------------------------------- |
| 503 on `/auth/oauth/google`     | Client ID/secret not set                             | Set `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET`, restart |
| Google `redirect_uri_mismatch`  | URI missing/different in Google Cloud                | Add the exact callback URI for the host you use                      |
| Lands on `/login?oauth_error=1` | State/cookie lost, exchange failed, unverified email | Start and finish on the same host; check API logs                    |
| Cookie not kept on staging/prod | Non-HTTPS or `Secure` mismatch                       | Serve HTTPS; set `AUTH_COOKIE_SECURE` explicitly if behind a proxy   |

## Gmail ingestion (reading bank alerts)

**Settings → Correo y Gmail → Connect** runs a second, per-user consent with the `gmail.modify` scope so the ingestion worker can read bank-alert emails and apply the `PAPITA_PROCESSED` label. It reuses the Google client above.

Signing in with Google does **not** grant mailbox access; each user connects Gmail separately.

1. **Enable the Gmail API** on the _same_ Google Cloud project that owns the OAuth client: **APIs & Services → Library → Gmail API → Enable**. Without it the worker fails with `403 accessNotConfigured`, even though the consent screen succeeded and the UI shows "Connected".
2. **Add a redirect URI** for the Gmail callback (in addition to the sign-in one):

   | How you run the SPA   | Redirect URI                                                  |
   | --------------------- | ------------------------------------------------------------- |
   | `make web-dev` (Vite) | `http://localhost:5173/api/v1/ingestion/gmail/oauth/callback` |
   | `make web-up` (nginx) | `http://localhost:3000/api/v1/ingestion/gmail/oauth/callback` |
   | Staging / production  | `https://<spa-host>/api/v1/ingestion/gmail/oauth/callback`    |

3. **OAuth consent screen**: while the app is in **Testing**, add each mailbox under **Test users** (otherwise `403 access_denied`), and note that Google expires refresh tokens after 7 days in this mode, so polling stops until the user clicks **Reconnect**. `gmail.modify` is a restricted scope; publishing for other users requires Google verification.
4. **Same client everywhere.** The worker (`ingestor` / `ingestor-orchestrator`) resolves the client as `GOOGLE_OAUTH_CLIENT_ID/SECRET`, falling back to `GMAIL_CLIENT_ID/SECRET` — the same order as the API. A refresh token only works with the client that issued it, so never point the API and worker at different clients. `JWT_SECRET_KEY` / `GMAIL_TOKEN_ENCRYPTION_KEY` must also match so the worker can decrypt stored tokens.
5. The user must leave the Gmail permission **ticked** on Google's consent screen. If it is unchecked the API revokes the token, stores nothing, and redirects to `/settings?tab=integrations&gmail=scope_missing`.
6. Turn on **Allow Gmail access** and add at least one allowed sender (fail-closed otherwise).

| Symptom                                      | Likely cause                                | Fix                                      |
| -------------------------------------------- | ------------------------------------------- | ---------------------------------------- |
| "Connected" but no transactions, 403 in logs | Gmail API not enabled on the project        | Enable it (step 1)                       |
| `gmail=scope_missing` banner                 | Gmail permission unticked at consent        | **Connect** again and tick it            |
| Worker `invalid_client`                      | API and worker use different Google clients | Align client ID/secret (step 4)          |
| Polling stops after ~7 days                  | Consent screen in Testing                   | **Reconnect**, or publish/verify the app |

## Security notes

- The PKCE verifier and `state` live server-side in a single-use, 10-minute transaction keyed by an opaque HttpOnly cookie (`papita_oauth_cv`).
- `return_to` is allowlisted to known SPA paths; anything else falls back to `/dashboard`.
- Button icons are self-hosted under `public/brand/` (CSP `img-src 'self'`).
