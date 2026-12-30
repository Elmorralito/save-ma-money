"""Short-lived server-side OAuth PKCE transaction store (Redis GETDEL + in-memory fallback)."""

from __future__ import annotations

import json
import logging
import secrets
import time
from threading import Lock

from redis import Redis
from redis.exceptions import RedisError

from papita_txnsapi.core.redis_keys import redis_key

logger = logging.getLogger(__name__)

_LOCK = Lock()
_TXNS: dict[str, tuple[float, dict[str, str]]] = {}
_MAX_ENTRIES = 1024


def _txn_key(txn_id: str) -> str:
    return redis_key("auth", "oauth-txn", txn_id)


def new_oauth_txn_id() -> str:
    """Return a fresh opaque single-use OAuth PKCE transaction ticket ID."""
    return secrets.token_urlsafe(24)


def store_oauth_txn(
    txn_id: str,
    payload: dict[str, str],
    *,
    ttl_seconds: int = 600,
    redis_client: Redis | None = None,
) -> None:
    """Persist an OAuth PKCE transaction server-side under a pre-generated ticket ID."""
    ttl = max(60, ttl_seconds)
    cleaned_id = txn_id.strip()
    if redis_client is not None:
        try:
            redis_client.set(_txn_key(cleaned_id), json.dumps(dict(payload)), ex=ttl)
            return
        except RedisError as exc:
            logger.warning("OAuth PKCE txn fell back to in-memory store: %s", type(exc).__name__)
    now = time.monotonic()
    expires_at = now + ttl
    with _LOCK:
        expired = [k for k, (exp, _val) in _TXNS.items() if exp <= now]
        for key in expired:
            _TXNS.pop(key, None)
        while len(_TXNS) >= _MAX_ENTRIES:
            oldest = next(iter(_TXNS))
            _TXNS.pop(oldest, None)
        _TXNS[cleaned_id] = (expires_at, dict(payload))


def create_oauth_txn(
    payload: dict[str, str],
    *,
    ttl_seconds: int = 600,
    redis_client: Redis | None = None,
) -> str:
    """Persist an OAuth PKCE transaction server-side and return an opaque ticket ID."""
    txn_id = new_oauth_txn_id()
    store_oauth_txn(txn_id, payload, ttl_seconds=ttl_seconds, redis_client=redis_client)
    return txn_id


def consume_oauth_txn(txn_id: str | None, *, redis_client: Redis | None = None) -> dict[str, str] | None:
    """Consume (one-time) and return a valid non-expired OAuth PKCE transaction."""
    if not txn_id or not isinstance(txn_id, str):
        return None
    cleaned_id = txn_id.strip()
    if not cleaned_id:
        return None
    if redis_client is not None:
        try:
            raw = redis_client.getdel(_txn_key(cleaned_id))
            if raw is not None:
                data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items()}
                return None
        except (RedisError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("OAuth PKCE txn Redis GETDEL failed; checking local fallback: %s", type(exc).__name__)
    now = time.monotonic()
    with _LOCK:
        entry = _TXNS.pop(cleaned_id, None)
    if entry is None:
        return None
    expires_at, payload = entry
    if expires_at <= now:
        return None
    return payload
