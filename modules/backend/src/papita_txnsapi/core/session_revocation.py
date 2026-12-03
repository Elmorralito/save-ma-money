"""Server-side revocation of access sessions, keyed by the JWT ``sid`` claim.

Stateless HS256 tokens cannot be recalled once issued, so logout records the session id
until the session's absolute cap (``session_exp``). Redis is the shared store across API
workers; an in-process map is always written too, so a single-process deployment (or a
Redis outage) still honors logouts handled by this process.

Key exports:
    SESSION_ID_CLAIM: JWT claim carrying the per-login session id.
    revoke_session: Record a session id as revoked until its absolute expiry.
    is_session_revoked: Check whether a session id was revoked.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from redis import Redis
from redis.exceptions import RedisError

from papita_txnsapi.core.redis_keys import redis_key

logger = logging.getLogger(__name__)

SESSION_ID_CLAIM = "sid"
# Bounds memory if Redis is down for a long time; Redis keeps recording past this cap.
_MAX_LOCAL_ENTRIES = 10_000

_local_lock = threading.Lock()
_local_revoked: dict[str, float] = {}


def _revoked_key(session_id: str) -> str:
    """Return the namespaced Redis key for a revoked session id."""
    return redis_key("auth", "revoked-session", session_id)


def _prune_local(now: float) -> None:
    """Drop in-process entries whose session cap already passed (caller holds the lock)."""
    for session_id in [sid for sid, expires_at in _local_revoked.items() if expires_at <= now]:
        del _local_revoked[session_id]


def revoke_session(client: Redis | None, session_id: str, session_exp: datetime) -> None:
    """Record ``session_id`` as revoked until ``session_exp``.

    Args:
        client: Shared Redis client, or ``None`` when Redis is disabled.
        session_id: Value of the token's ``sid`` claim.
        session_exp: Absolute session cap; after it the token cannot be renewed anyway.
    """
    ttl_seconds = int((session_exp - datetime.now(timezone.utc)).total_seconds())
    if ttl_seconds <= 0:
        return
    now = time.time()
    with _local_lock:
        _prune_local(now)
        if len(_local_revoked) < _MAX_LOCAL_ENTRIES:
            _local_revoked[session_id] = now + ttl_seconds
    if client is None:
        return
    try:
        client.set(_revoked_key(session_id), "1", ex=ttl_seconds)
    except RedisError as exc:
        logger.warning("Session revocation not persisted to Redis: %s", type(exc).__name__)


def is_session_revoked(client: Redis | None, session_id: str) -> bool:
    """Return whether ``session_id`` was revoked by a logout.

    A Redis failure falls back to the in-process record instead of rejecting every request.

    Args:
        client: Shared Redis client, or ``None`` when Redis is disabled.
        session_id: Value of the token's ``sid`` claim.

    Returns:
        ``True`` when the session must be treated as logged out.
    """
    with _local_lock:
        expires_at = _local_revoked.get(session_id)
    if expires_at is not None and expires_at > time.time():
        return True
    if client is None:
        return False
    try:
        return bool(client.exists(_revoked_key(session_id)))
    except RedisError as exc:
        logger.warning("Session revocation check used in-process state only: %s", type(exc).__name__)
        return False


def clear_local_revocations() -> None:
    """Forget in-process revocations (test isolation)."""
    with _local_lock:
        _local_revoked.clear()


__all__ = ["SESSION_ID_CLAIM", "clear_local_revocations", "is_session_revoked", "revoke_session"]
