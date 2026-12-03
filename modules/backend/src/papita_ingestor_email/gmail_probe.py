"""Live, read-only reachability check for one owner's Gmail connection.

The probe refreshes the stored per-user token and calls ``users.getProfile``. It never lists
or modifies messages and never creates the processed label (``GmailSource.connect`` would), so
it is safe to call from a status endpoint. Results are classified into stable ``error_code``
values so the UI can show an actionable fix instead of a raw Google error.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum

from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from papita_ingestor_core.errors import IngestorConnectionError
from papita_ingestor_email.gmail_credentials import gmail_settings_for_refresh_token, refresh_token_from_connection
from papita_ingestor_email.parsers.security import redact_sensitive_text
from papita_txnsmodel.access.ingestion.dto import IngestionConnectionDTO

logger = logging.getLogger(__name__)

_GMAIL_MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
PROBE_CACHE_TTL_SECONDS = 30.0
_PROBE_CACHE_MAX_ENTRIES = 1024
_probe_cache: dict[str, tuple[float, "GmailProbeResult"]] = {}
_probe_cache_lock = threading.Lock()


class GmailProbeState(str, Enum):
    """Outcome of a live Gmail reachability check."""

    DISABLED = "disabled"
    NOT_CONNECTED = "not_connected"
    OK = "ok"
    ERROR = "error"


class GmailProbeErrorCode(str, Enum):
    """Actionable failure categories surfaced to the UI."""

    CLIENT_NOT_CONFIGURED = "client_not_configured"
    TOKEN_UNREADABLE = "token_unreadable"
    INVALID_GRANT = "invalid_grant"
    API_DISABLED = "api_disabled"
    INSUFFICIENT_SCOPE = "insufficient_scope"
    AUTH_FAILED = "auth_failed"
    NETWORK_ERROR = "network_error"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class GmailProbeResult:
    """Immutable probe outcome (no tokens or message content).

    Attributes:
        state: Overall outcome.
        access_enabled: Whether the owner's saved "Allow Gmail access" flag is on.
        error_code: Set when ``state`` is ``ERROR``.
        message: Short, redacted detail for logs and tooltips; never raw Google bodies.
        mailbox_email: Address reported by Gmail when the probe succeeds.
        checked_at: UTC time the probe ran.
    """

    state: GmailProbeState
    access_enabled: bool
    error_code: GmailProbeErrorCode | None = None
    message: str | None = None
    mailbox_email: str | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def _error(code: GmailProbeErrorCode, message: str) -> GmailProbeResult:
    """Build an ERROR result for a connection whose access flag is on."""
    return GmailProbeResult(
        state=GmailProbeState.ERROR,
        access_enabled=True,
        error_code=code,
        message=message,
    )


def _classify_http_error(exc: HttpError) -> tuple[GmailProbeErrorCode, str]:
    """Map a Gmail API HTTP error to an actionable code.

    Args:
        exc: Error returned by the Google discovery client.

    Returns:
        Error code and a one-line message that never echoes the raw response body.
    """
    status = getattr(exc.resp, "status", None)
    body = (exc.content or b"").decode("utf-8", errors="replace")
    if status == 403 and ("accessNotConfigured" in body or "SERVICE_DISABLED" in body):
        return GmailProbeErrorCode.API_DISABLED, "Gmail API is not enabled on the Google Cloud project"
    if status == 403 and ("insufficientPermissions" in body or "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in body):
        return GmailProbeErrorCode.INSUFFICIENT_SCOPE, "Granted token lacks the Gmail scope"
    if status == 401:
        return GmailProbeErrorCode.AUTH_FAILED, "Google rejected the access token"
    return GmailProbeErrorCode.UNKNOWN, f"Gmail API returned HTTP {status}"


def _classify_refresh_error(exc: RefreshError) -> tuple[GmailProbeErrorCode, str]:
    """Map a token-refresh rejection to an actionable code.

    Args:
        exc: Error raised while exchanging the refresh token.

    Returns:
        Error code and a redacted message (Google text may echo token fragments).
    """
    text = redact_sensitive_text(str(exc))
    if "invalid_grant" in text:
        return GmailProbeErrorCode.INVALID_GRANT, "Google revoked or expired this connection"
    if "invalid_client" in text:
        return GmailProbeErrorCode.CLIENT_NOT_CONFIGURED, "Google client does not match the token"
    return GmailProbeErrorCode.AUTH_FAILED, "Token refresh was rejected by Google"


def _credentials_for(connection: IngestionConnectionDTO) -> Credentials:
    """Build refreshable Google credentials from the owner's stored token.

    Args:
        connection: Owner's email ingestion connection with an encrypted refresh token.

    Returns:
        Credentials without an access token; the caller must refresh them.

    Raises:
        IngestorConnectionError: When the token cannot be decrypted or the client is not configured.
    """
    refresh_token = refresh_token_from_connection(connection)
    settings = gmail_settings_for_refresh_token(refresh_token)
    return Credentials(
        token=None,
        refresh_token=settings.refresh_token,
        token_uri=settings.token_uri,
        client_id=settings.client_id,
        client_secret=settings.client_secret,
        scopes=[_GMAIL_MODIFY_SCOPE],
    )


def _probe_live(credentials: Credentials) -> GmailProbeResult:
    """Refresh the access token and call ``users.getProfile`` once.

    Args:
        credentials: Refreshable credentials built by ``_credentials_for``.

    Returns:
        OK with the mailbox address, or a classified ERROR result.
    """
    try:
        credentials.refresh(Request())
    except RefreshError as exc:
        code, message = _classify_refresh_error(exc)
        return _error(code, message)
    except TransportError as exc:
        logger.warning("Gmail probe could not reach Google token endpoint: %s", redact_sensitive_text(str(exc)))
        return _error(GmailProbeErrorCode.NETWORK_ERROR, "Could not reach Google to refresh the token")

    try:
        service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        profile = service.users().getProfile(userId="me").execute()
    except HttpError as exc:
        code, message = _classify_http_error(exc)
        logger.warning("Gmail probe failed code=%s status=%s", code.value, getattr(exc.resp, "status", None))
        return _error(code, message)
    except (TransportError, OSError) as exc:
        logger.warning("Gmail probe transport error: %s", redact_sensitive_text(str(exc)))
        return _error(GmailProbeErrorCode.NETWORK_ERROR, "Could not reach the Gmail API")

    mailbox = str(profile.get("emailAddress") or "").strip().lower() or None
    return GmailProbeResult(state=GmailProbeState.OK, access_enabled=True, mailbox_email=mailbox)


def probe_gmail_connection(connection: IngestionConnectionDTO | None) -> GmailProbeResult:
    """Check whether the owner's Gmail access is allowed and the Gmail API accepts its token.

    Fail-closed ordering: no connection or token short-circuits to ``not_connected``; access switched
    off short-circuits to ``disabled`` without contacting Google.

    Args:
        connection: Owner's email ingestion connection, or ``None`` when none exists.

    Returns:
        A classified result. Never raises for expected Google or configuration failures.
    """
    if connection is None or not (connection.gmail_refresh_token_enc or "").strip():
        return GmailProbeResult(state=GmailProbeState.NOT_CONNECTED, access_enabled=False)

    if not connection.gmail_access_enabled:
        return GmailProbeResult(state=GmailProbeState.DISABLED, access_enabled=False)

    try:
        credentials = _credentials_for(connection)
    except IngestorConnectionError as exc:
        # The worker/API raise this for both an undecryptable token and a missing Google client pair.
        message = redact_sensitive_text(str(exc))
        if "client" in str(exc).lower():
            return _error(GmailProbeErrorCode.CLIENT_NOT_CONFIGURED, message)
        return _error(GmailProbeErrorCode.TOKEN_UNREADABLE, message)

    return _probe_live(credentials)


def _probe_cache_key(connection: IngestionConnectionDTO) -> str:
    # Keyed on the sealed token so reconnect/disconnect never serves a stale verdict.
    token_digest = hashlib.sha256((connection.gmail_refresh_token_enc or "").encode()).hexdigest()
    return f"{connection.owner_id}:{token_digest}"


def probe_gmail_connection_cached(
    connection: IngestionConnectionDTO | None, *, ttl_seconds: float = PROBE_CACHE_TTL_SECONDS
) -> GmailProbeResult:
    """Like :func:`probe_gmail_connection`, but reuse a recent live result for the same owner and token.

    Bounds how often polling or repeated re-checks hit Google. Short-circuit outcomes (not connected,
    disabled) are never cached because they cost nothing and must reflect toggles immediately.

    Args:
        connection: Owner's email ingestion connection, or ``None`` when none exists.
        ttl_seconds: How long a live result is reused.

    Returns:
        A classified probe result.
    """
    if connection is None or not connection.gmail_access_enabled or not (connection.gmail_refresh_token_enc or ""):
        return probe_gmail_connection(connection)

    key = _probe_cache_key(connection)
    now = time.monotonic()
    with _probe_cache_lock:
        cached = _probe_cache.get(key)
    if cached is not None and now - cached[0] < ttl_seconds:
        return cached[1]

    result = probe_gmail_connection(connection)
    with _probe_cache_lock:
        if len(_probe_cache) >= _PROBE_CACHE_MAX_ENTRIES:
            _probe_cache.clear()
        _probe_cache[key] = (now, result)
    return result


def clear_probe_cache() -> None:
    """Drop all cached probe results (tests and credential changes)."""
    with _probe_cache_lock:
        _probe_cache.clear()


__all__ = [
    "GmailProbeErrorCode",
    "GmailProbeResult",
    "GmailProbeState",
    "clear_probe_cache",
    "probe_gmail_connection",
    "probe_gmail_connection_cached",
]
