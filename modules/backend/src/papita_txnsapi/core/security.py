"""JWT token management and authentication for the API.

Uses self-hosted HS256 JWT issuance and validation with ``Settings.JWT_SECRET_KEY``.

``AuthSecurityManager`` is a process singleton configured once from ``Settings``.
Call :meth:`AuthSecurityManager.reset_instances` after clearing ``get_settings``
cache when tests swap secrets.

Key exports:
    AuthSecurityManager: Issue and validate JWTs for protected routes.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import jwt
from jwt.exceptions import PyJWTError

from papita_txnsapi.config.settings import Settings
from papita_txnsapi.core.session_revocation import SESSION_ID_CLAIM
from papita_txnsmodel.utils.classutils import MetaSingleton

logger = logging.getLogger(__name__)

_SESSION_EXP_CLAIM = "session_exp"


@dataclass(frozen=True, slots=True)
class IssuedAccessToken:
    """Access JWT plus the lifetimes the cookie and client should honor.

    Attributes:
        access_token: Encoded HS256 JWT.
        expires_in: Seconds until the access token ``exp`` claim.
        cookie_max_age: Seconds until the absolute session cap (``session_exp``).
    """

    access_token: str
    expires_in: int
    cookie_max_age: int


def _as_utc(value: datetime) -> datetime:
    """Return ``value`` as an aware UTC datetime."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _claim_datetime(value: object) -> datetime | None:
    """Parse a JWT numeric or datetime claim into UTC."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    if isinstance(value, datetime):
        return _as_utc(value)
    return None


class AuthSecurityManager(metaclass=MetaSingleton):  # pylint: disable=too-many-instance-attributes
    """Singleton manager for JWT issuance and token decoding."""

    def __init__(self, settings: Settings) -> None:
        self.auth_provider = settings.AUTH_PROVIDER
        self.secret_key = settings.JWT_SECRET_KEY
        self.algorithm = settings.JWT_ALGORITHM
        self.expiration_time = settings.JWT_EXPIRATION_TIME_SECONDS
        self.session_max_age = settings.BFF_SESSION_MAX_AGE_SECONDS
        self.token_type = settings.JWT_TOKEN_TYPE

    @classmethod
    def reset_instances(cls) -> None:
        """Drop the MetaSingleton instance so the next call re-reads Settings."""
        MetaSingleton._instances.pop(cls, None)  # pylint: disable=protected-access

    def generate_token(self, user_id: str) -> str:
        """Build and encode an HS256 JWT for ``user_id``."""
        return self.issue_access_token(user_id).access_token

    def issue_access_token(self, user_id: str) -> IssuedAccessToken:
        """Issue a new access token with a fresh absolute session cap.

        Args:
            user_id: Tenant user id stored in the ``sub`` claim.

        Returns:
            Encoded token and the access and cookie lifetimes.
        """
        now = datetime.now(timezone.utc)
        session_exp = now + timedelta(seconds=self.session_max_age)
        return self._encode_access(
            user_id=user_id,
            now=now,
            session_exp=session_exp,
            session_id=secrets.token_urlsafe(16),
        )

    def session_claims(self, token: str) -> tuple[str, datetime] | None:
        """Return the ``sid`` and absolute session cap of a signed token, even if ``exp`` passed.

        Args:
            token: Access JWT from the bearer header or session cookie.

        Returns:
            ``(session_id, session_exp)``, or ``None`` when the signature, type, or claims are invalid.
        """
        payload = self._decode_ignoring_exp(token)
        if payload is None or payload.get("type") != self.token_type:
            return None
        session_id = payload.get(SESSION_ID_CLAIM)
        session_exp = _claim_datetime(payload.get(_SESSION_EXP_CLAIM))
        if not isinstance(session_id, str) or not session_id or session_exp is None:
            return None
        return session_id, session_exp

    def renew_access_token(
        self,
        token: str,
        *,
        is_revoked: Callable[[str], bool] | None = None,
    ) -> IssuedAccessToken | None:
        """Reissue an access token inside the existing absolute session cap.

        The signature must verify. ``exp`` may already be past. The session is
        not extended past ``session_exp`` (or ``iat`` plus the configured cap
        for tokens issued before that claim existed).

        Tokens without a ``sid`` claim (issued before logout revocation existed) are not
        renewed, so they cannot outlive their own ``exp``.

        Args:
            token: Current access JWT from the bearer header or session cookie.
            is_revoked: Optional check that returns ``True`` for a logged-out ``sid``.

        Returns:
            A new access token, or ``None`` when the token cannot be renewed.
        """
        payload = self._decode_ignoring_exp(token)
        if payload is None or payload.get("type") != self.token_type:
            return None
        user_id = payload.get("sub")
        if not isinstance(user_id, str) or not user_id.strip():
            return None
        session_id = payload.get(SESSION_ID_CLAIM)
        if not isinstance(session_id, str) or not session_id or (is_revoked is not None and is_revoked(session_id)):
            return None
        now = datetime.now(timezone.utc)
        session_exp = self._session_cap(payload)
        if session_exp is None or now >= session_exp:
            return None
        return self._encode_access(user_id=user_id, now=now, session_exp=session_exp, session_id=session_id)

    def _session_cap(self, payload: dict[str, Any]) -> datetime | None:
        """Absolute session end: ``session_exp``, else ``iat`` plus the configured cap."""
        session_exp = _claim_datetime(payload.get(_SESSION_EXP_CLAIM))
        if session_exp is not None:
            return session_exp
        issued_at = _claim_datetime(payload.get("iat"))
        return None if issued_at is None else issued_at + timedelta(seconds=self.session_max_age)

    def _encode_access(
        self,
        *,
        user_id: str,
        now: datetime,
        session_exp: datetime,
        session_id: str,
    ) -> IssuedAccessToken:
        """Encode an access JWT that expires no later than ``session_exp``."""
        access_exp = min(now + timedelta(seconds=self.expiration_time), session_exp)
        payload = {
            "sub": user_id,
            "exp": access_exp,
            "iat": now,
            "type": self.token_type,
            _SESSION_EXP_CLAIM: int(session_exp.timestamp()),
            SESSION_ID_CLAIM: session_id,
        }
        encoded = jwt.encode(payload, self.secret_key, algorithm=self.algorithm)
        return IssuedAccessToken(
            access_token=encoded,
            expires_in=max(int((access_exp - now).total_seconds()), 1),
            cookie_max_age=max(int((session_exp - now).total_seconds()), 1),
        )

    def _decode_ignoring_exp(self, token: str) -> dict | None:
        """Decode a signed JWT without rejecting an elapsed ``exp`` claim."""
        if not token or not token.strip():
            return None
        try:
            payload = jwt.decode(
                token,
                self.secret_key,
                algorithms=[self.algorithm],
                options={"verify_exp": False},
            )
        except PyJWTError as exc:
            logger.debug("Token renew decode failed: %s", exc)
            return None
        return payload if isinstance(payload, dict) else None

    def authenticate_and_generate_token(
        self,
        username: str,
        password: str,
        verify_credentials: Callable[[str, str], str | None],
    ) -> str | None:
        """Verify credentials via callback and return an access token when valid."""
        if not username or not password:
            logger.debug("Authentication skipped: missing username or password")
            return None
        user_id = verify_credentials(username, password)
        if user_id is None:
            logger.debug("Authentication failed for username=%s", username)
            return None
        token = self.generate_token(user_id)
        logger.debug("Token generated for user_id=%s", user_id)
        return token

    def decode_token(self, token: str, *, expected_type: str | None = None) -> dict | None:
        """Decode and validate an HS256 JWT; return the payload or None if invalid."""
        if not token or not token.strip():
            return None
        try:
            payload = jwt.decode(
                token,
                self.secret_key,
                algorithms=[self.algorithm],
            )
            if expected_type is not None and payload.get("type") != expected_type:
                logger.debug("Token type mismatch: expected=%s got=%s", expected_type, payload.get("type"))
                return None
            return payload
        except PyJWTError as exc:
            logger.debug("Token decode failed: %s", exc)
            return None
