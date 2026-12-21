# save-ma-money on Compose-on-Proxmox — migration analysis and plan

| Field | Value |
|-------|-------|
| **Status** | Proposed (2026-12-16); nothing implemented |
| **Semantic** | `ops/` (delivery and runtime packaging; no domain features) |
| **Issue** | To be filed as `ops/PPT-NNN: [infra] Adopt the papita Compose-PVE delivery contract` |
| **Cross-repo plan** | `docs/architecture/compose-pve-delivery-plan.md` in papita-project-framework ([PR #5](https://github.com/Elmorralito/papita-project-framework/pull/5)); phases P-1 to P5 and scenarios S1 to S25 are named after it |
| **Backlog item** | [`.strata/issues/20261216-01-compose-pve-delivery.md`](../../.strata/issues/20261216-01-compose-pve-delivery.md) |

save-ma-money is the first app to move (phase P2): it has the lowest traffic, it is already
Compose-first, and it is not public. This document records what runs today, the target on a
Proxmox guest, the repo changes, the cutover and the open questions.

Placeholders, matching the framework plan: `CT-SMM` is the app guest; `CT-PG` (shared Postgres
18), `CT-HATCHET` (shared Hatchet Lite), `CT-RUNNER` (self-hosted CI runner), `CT-MON`
(monitoring) and `edge-gw` (the Caddy edge pair) are lab guests; `SMA_PROD` is the Hatchet tenant;
`<owner>`, `<LAB_DOMAIN>` and `<tailnet>` stand for real values that stay out of the repo.

## 1. Current state (read from `main`, 2026-12-16)

| Area | Today |
|------|-------|
| Images | `ghcr.io/<owner>/save-ma-money-backend` (UID `10001`; roles: uvicorn `papita_txnsapi.main:app`, `alembic -c /app/alembic.ini upgrade head`, `python -m backend.domains.ingestion.cli --orchestrator --skip-env-file`) and `ghcr.io/<owner>/save-ma-money-web` (`nginx-unprivileged`, UID `101`, `:8080`). Published by `docker-release.yml` on tags after a Trivy scan and an image smoke. |
| Continuous delivery | **None.** No workflow deploys anything; tags only publish images. |
| Local stack | Root `compose.yaml` (B0): `postgres-db` (Postgres 15), `redis`, `migrate`, `api` (with `extra_hosts`), `web`, and profiles for the legacy `ingestor`, the Hatchet stack (`hatchet-postgres`, `hatchet-lite-dev:latest`, `hatchet-token`, `ingestor-orchestrator` with its healthcheck disabled) and `ai-agent`. |
| K8s | A Helm chart in `deploy/helm/save-ma-money` (backend, web, migrate Job, orchestrator ingestor worker, NetworkPolicy) with `values.lab.yaml` and `deploy/scripts/deploy-dev.sh`. It runs in the lab K8s today (owner, 2026-12-16; the hub defines its namespace and Helm deploy identity). **Where its database lives is unconfirmed** (open question Q1). |
| Egress | The chart's NetworkPolicy comment says "no public or cloud egress", but Google sign-in and Gmail polling need outbound HTTPS. |
| Framework | **Not a papita-framework consumer**: no `.papita/`, no `papita-platform` dependency. It will consume only the pinned CLI (Q2). |
| Hatchet | `hatchet-sdk >=2.0.3,<3`, so the engine must be v0.80 or newer (framework preflight 17.2). |
| Agent docs | `.cursor/rules/gen-custom/project_structure.mdc` still describes `modules/api/` and the `save-ma-money-api` image; the code is in `modules/backend` and the image is `save-ma-money-backend`. |

## 2. Target topology

### 2.1 App guest (`CT-SMM`, `local-lvm`, 2 vCPU, 2 GiB, power class `daytime`)

A standalone deploy file, `deploy/compose/compose.deploy.yaml`, plus a `prod` overlay. Root
`compose.yaml` stays the local developer stack, unchanged.

| Service | Notes |
|---------|-------|
| `web` | `:8080` published on the guest LAN address for `edge-gw` only; `read_only: true`, `tmpfs: [/tmp]`; SSE stays unbuffered on `/api/v1/ai/chat/stream` |
| `api` | `:8000`, internal only; `DEBUG=false`, `DOCS_ENABLED=false`, `AUTH_COOKIE_SECURE=true`; `read_only: true`, `tmpfs: [/tmp]`; no `extra_hosts` |
| `redis` | `redis:7-alpine` with `deploy/redis/redis.conf`; internal only; ephemeral (cache, rate limit, idempotency) |
| `ingestor-orchestrator` | Hatchet worker on `CT-HATCHET` (`hatchet-grpc.<LAB_DOMAIN>:443`, `HATCHET_CLIENT_TLS_STRATEGY=tls`, a re-issued `SMA_PROD` token); healthcheck on the worker health port instead of `disable: true`; `stop_grace_period` matched to the longest task |
| `migrate` | `profiles: ["migrate"]`; the guest reconcile runs it with `docker compose run --rm migrate` before `up --wait` |

Not carried into the deploy file: `postgres-db`, `hatchet-postgres`, `hatchet-lite`,
`hatchet-token`, the legacy polling `ingestor` and the `ai-agent` sidecar. The Qwen finance model
is wired in P2: `QWEN_FINANCE_BASE_URL` points at `barely-ai-agent` (`:8080`) on the LAN, and
`QWEN_FINANCE_MODEL` (default `qwen-finance-lora`) must match the model name that server reports.

Every service follows `papita compose check`: numeric non-root `user`, `read_only`,
`cap_drop: [ALL]`, `no-new-privileges`, memory limits, a healthcheck, and an image pinned by digest
in `deploy/compose/images.prod.yaml`. The enabled services' chart limits add up to about 1 GiB
(backend 512 MiB, orchestrator worker 384 MiB, web 128 MiB) plus Redis, inside the 2 GiB guest.

### 2.2 Database

A dedicated role and database for `papita_transactions` on `CT-PG`, created by an approved
shared-database change; `alembic upgrade head` creates the schema. That gives the app the same WAL
archive to S3 (point-in-time recovery) and streaming replica as the other apps, without running
Postgres on the NAS or inside the disposable app guest. Existing data moves with `pg_dump` and
`pg_restore` while writers are stopped; a Postgres 15 dump restores into Postgres 18.

### 2.3 Ingress and trusted hosts (the critical difference from Piggies)

- `exposure: tailnet`: reachable on the LAN and the tailnet through `edge-gw` TLS only; never on
  CloudFront or the AWS relay.
- `modules/web/nginx.conf` forwards `Host $http_host` on `/api/`. With `DEBUG=false`, the API's
  `TrustedHostMiddleware` then needs `ALLOWED_HOSTS` to include the external `<LAB_DOMAIN>` and
  `<tailnet>` hostnames as well as `api` and `127.0.0.1`, and `ALLOWED_ORIGINS` must list the HTTPS
  origins.
- `GOOGLE_OAUTH_REDIRECT_URI` and the redirect URIs registered in the Google console change to the
  new hostname.

### 2.4 Per-service secrets

`papita-ssm-sync` renders `0400` files under `/run/papita-secrets/` from
`/papita/lab/save-ma-money/prod/*`:

| File | Contents | Mounted by |
|------|----------|-----------|
| `backend.env` | `DATABASE_URL`, `JWT_SECRET_KEY` | `migrate`, `api`, `ingestor-orchestrator` |
| `google.env` | `GOOGLE_OAUTH_*`, `GMAIL_TOKEN_ENCRYPTION_KEY` | `api`, `ingestor-orchestrator` |
| `hatchet.env` | `HATCHET_CLIENT_TOKEN` | `ingestor-orchestrator` |

If `migrate` turns out to need only `DATABASE_URL`, give it its own file instead of `backend.env`.

No shared Gmail refresh token is needed. The Hatchet worker (`--orchestrator`) skips the
shared-credential preflight; its hourly cron enqueues only connections that store an encrypted
refresh token (`papita_ingestor_email/orchestrator.py`), and each run decrypts that per-user token
and pairs it with `GOOGLE_OAUTH_CLIENT_ID`/`SECRET` (`gmail_credentials.py`). The token cipher is
derived from `JWT_SECRET_KEY` and `GMAIL_TOKEN_ENCRYPTION_KEY`, so `ingestor-orchestrator` needs
both `backend.env` and `google.env`. `GMAIL_REFRESH_TOKEN` is only read by the legacy polling
`ingestor`, which is not carried over.

### 2.5 Guest firewall

- Ingress: TCP `8080` from the `edge-gw` addresses only; TCP `22` from `CT-RUNNER` (ForceCommand
  reconcile key); metrics from `CT-MON`.
- Egress: TCP `5432` to `CT-PG`, TCP `443` to `CT-HATCHET`, TCP `8080` to
  `barely-ai-agent` (Qwen finance model), and **TCP `443` to the internet** for Google sign-in and the Gmail API; other
  private and tailnet ranges blocked.

### 2.6 Night schedule

Power class `daytime`: the guest sleeps from 23:00 to 07:00 local. The ingest cron is limited to
awake hours in UTC so the shared engine does not queue runs that time out, and the 24-hour Gmail
lookback catches up at 07:00.

## 3. Strategy

### 3.1 Prerequisites outside this repo

1. P-1 cluster and NAS gate passed; P0 framework release (contract, `papita compose check|render`,
   reconcile script, reusable compose workflows); P1 hub work (`CT-SMM` provisioned, `edge-gw` in
   front of K8s, Hatchet on `CT-HATCHET` with TLS and re-issued tokens, SSM paths,
   `papita-ssm-sync`).
2. Read-only discovery (framework step 19): where its data lives in K8s today (Q1), and the
   `SMA_PROD` token.

### 3.2 PR breakdown

Each PR follows `github_issue_conventions.mdc`, gets its own approval and pairs with `.strata/`.

| # | PR | Contents | Checks |
|---|----|----------|--------|
| 1 | Plan (this document) | This file, the design README link, the `.strata` backlog item | docs only |
| 2 | Compose contract | `.papita/compose.yaml`; `deploy/compose/compose.deploy.yaml`, `compose.prod.yaml`, `images.prod.yaml`; a SHA-pinned `compose-check` job (installs a pinned `papita-platform` CLI); fix `project_structure.mdc` | `papita compose check --env prod`, pre-commit |
| 3 | Delivery workflow | `.github/workflows/deploy.yml` after `docker-release.yml`: resolve digests, `reusable-gitops-promote`, `reusable-compose-sync`, `reusable-http-smoke` on `/api/v1/health/live` and `/` | actionlint, one deploy |
| 4 | Retire Helm (P5) | Remove `deploy/helm/save-ma-money/` and `deploy/scripts/deploy-dev.sh` if unused | full CI |

There is one deploy environment, `prod` (the repo's `environments/production`), because the plan
has one guest and no preprod guest for this app. Releases therefore go straight to prod behind the
environment approval, and scenario S1 runs as a prod-only release. A `staging` env can be added to
the contract later if a second guest is provisioned.

### 3.3 P2 cutover

1. Merge PRs 2 and 3.
2. Create the role and database on `CT-PG` (approved). Stop the K8s writers, `pg_dump` from
   wherever discovery found the data (Q1), `pg_restore`, and compare row counts.
3. First deploy to `CT-SMM` through `deploy.yml` (environment approval).
4. Verify: `/api/v1/health/live`; password and Google sign-in; Gmail connect; one Hatchet ingest run;
   SSE chat streaming; one Qwen finance call through `barely-ai-agent`; requests through both the LAN and the tailnet hostnames pass
   `ALLOWED_HOSTS` and CORS.
5. Flip the `edge-gw` route to `CT-SMM` and, **in the same window, scale any K8s save-ma-money
   workers to 0**, so Gmail is never polled by two workers.
6. Soak for 3 days: drift check green, no alerts, deploy scenarios S1 to S4 rehearsed on this app.

**Rollback:** route `edge-gw` back and scale K8s up. If the database moved, the old copy stays
read-only until the soak ends.

## 4. Risks

| Risk | Mitigation |
|------|-----------|
| Gmail polled twice during the flip | Scale K8s workers to 0 in the same window |
| `ALLOWED_HOSTS` or OAuth redirect mismatch locks users out | Test every hostname in step 4 before the flip |
| A guest or node restart is a full outage (single guest on `local-lvm`) | Acceptable for a private app; the guest returns with its node, or a replacement is deployed from the release bundle (S6) |
| Night sleep queues failing cron runs on the shared engine | Cron limited to awake hours (2.6) |
| Real identifiers leak into the new files | Placeholders only; gitleaks and `papita doctor secrets` in CI |

## 5. Open questions

- **Q1 (partly resolved).** It runs in the lab K8s today (owner, 2026-12-16), so P2 is a migration.
  Still open: where its database lives. Inspecting the namespace needs a working `kubectl` login
  (the local credentials were rejected on 2026-12-16).
- **Q2 (resolved).** Run only the pinned `papita` CLI for `compose check|render` in CI; no
  `.papita/project.toml` and no agent sync.
- **Q3 (resolved).** The Hatchet ingest cron uses per-user tokens from the database, so there is no
  shared Gmail secret file (section 2.4).
- **Q4 (resolved).** The Qwen finance model is wired in P2 (`QWEN_FINANCE_BASE_URL` to
  `barely-ai-agent`, section 2.1).
