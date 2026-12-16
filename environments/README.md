# Environments — Papita / save-ma-money

All runtime secrets and Compose variables live under **`environments/<name>/`**. Pick one active environment; do not scatter `.env` files under `modules/` or `docker/`.

## Names

| Folder       | Database                           | Auth                                      | Typical use                            |
| ------------ | ---------------------------------- | ----------------------------------------- | -------------------------------------- |
| `local`      | B0 Docker Postgres                 | Self-hosted HS256 + optional Google OAuth | Day-to-day Compose API (`make api-up`) |
| `staging`    | Any Postgres URL (pooler optional) | Self-hosted HS256 + optional Google OAuth | Staging                                |
| `production` | Any Postgres URL (pooler optional) | Self-hosted HS256 + optional Google OAuth | Production (tighter CORS)              |

**Auth direction:** the API owns identity (Google sign-in; password register/login only when `PASSWORD_AUTH_ENABLED=true`, for smoke/e2e scripts). Set `JWT_SECRET_KEY` (and a separate `GMAIL_TOKEN_ENCRYPTION_KEY` when `DEBUG=false`), and `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` to enable Google — see [`modules/web/docs/oauth-google-setup.md`](../modules/web/docs/oauth-google-setup.md).

## Selecting the active environment

**Parameter:** `PAPITA_ENV` (default **`local`**).

```bash
export PAPITA_ENV=local          # API Settings, default Alembic/Compose
export PAPITA_ENV=staging        # staging secrets / optional pooler smoke
```

Deploy scripts also accept `--env <name>`:

```bash
./bin/bash/alembic.sh upgrade --env local
PAPITA_ENV=local make auth-smoke     # Auth DoD (JWT → /auth/me + accounts)
PAPITA_ENV=staging make b1-smoke     # optional pooler connectivity; not Auth DoD
```

Compose API (PPT-045) — uvicorn runs **in the API container**:

```bash
# Canonical: api + Postgres + Redis + migrate (uvicorn via Dockerfile CMD)
make api-up
# Or full explicit stack: make stack-up

make redis-smoke      # GET /health/ready + /health/redis against the API container
```

### Uvicorn bind vs Settings vs Compose publish

| Variable / flag          | Where                                | Role                                                                         |
| ------------------------ | ------------------------------------ | ---------------------------------------------------------------------------- |
| Compose image `CMD`      | `docker/api/Dockerfile`              | Actual uvicorn bind: literal `0.0.0.0:8000` (no `--reload`)                  |
| Settings `HOST` / `PORT` | `environments/<env>/.env` (optional) | **Unused for bind** (compat only); Compose `CMD` is SSOT                     |
| `API_PORT`               | Compose `.env`                       | Host→container **publish** map (`${API_PORT}:8000`), not in-container listen |

Do not pass `--workers` on B0 without Redis rate limits (`REDIS_RATE_LIMIT_ENABLED=true`). See [`modules/backend/README.md`](../modules/backend/README.md) § Workers vs Redis.

### Redis (PPT-043)

| Context                       | `REDIS_URL`                        | Notes                                                           |
| ----------------------------- | ---------------------------------- | --------------------------------------------------------------- |
| Compose `api` service         | `redis://redis:6379/0` (hardcoded) | Used by `make api-up` / `stack-up`; rate-limit default **true** |
| Host tooling vs Compose Redis | `redis://localhost:6379/0`         | Only for host-side clients; API container never uses this       |
| Staging / production          | Managed `rediss://…`               | Placeholders in `staging` / `production` `.env.example`         |

Config file: [`docker/redis/redis.conf`](../docker/redis/redis.conf) (AOF, 256mb maxmemory, allkeys-lru).

## Setup

```bash
cp environments/local/.env.example environments/local/.env
# set DATABASE_URL / DB_* and JWT_SECRET_KEY; optionally GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_CLIENT_SECRET

cp environments/staging/.env.example environments/staging/.env
# fill Auth + optional pooler / migrations URLs (never commit)
```

- Commit only `*.env.example` and this README.
- Real `.env` files are gitignored (`environments/**/.env`).
- `AUTH_PROVIDER` — `local` (the only supported value): the API verifies passwords and mints HS256 JWTs.
- API package docs: [`modules/backend/README.md`](../modules/backend/README.md)
