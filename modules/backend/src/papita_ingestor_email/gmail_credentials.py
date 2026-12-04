"""Per-user Gmail OAuth material for the ingestion worker.

Client id and secret stay in ``GMAIL_*`` env. The refresh token comes from the
owner's encrypted ``ingestion_connections`` row.
"""

from __future__ import annotations

import logging
import os

from cryptography.fernet import InvalidToken

from papita_ingestor_core.errors import IngestorConnectionError
from papita_ingestor_email.settings import GmailSettings
from papita_txnsmodel.access.ingestion.dto import IngestionConnectionDTO
from papita_txnsmodel.security.gmail_token_crypto import build_gmail_token_fernet

logger = logging.getLogger(__name__)

_DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
_DEFAULT_PROCESSED_LABEL = "PAPITA_PROCESSED"


def refresh_token_from_connection(connection: IngestionConnectionDTO) -> str:
    """Decrypt the refresh token stored on ``connection``.

    Args:
        connection: Owner connection row that includes ``gmail_refresh_token_enc``.

    Returns:
        Plain refresh token for this owner only.

    Raises:
        IngestorConnectionError: When the ciphertext, JWT secret, or decrypt fails.
    """
    ciphertext = (connection.gmail_refresh_token_enc or "").strip()
    if not ciphertext:
        raise IngestorConnectionError("Gmail refresh token missing for this connection")

    jwt_secret = (os.environ.get("JWT_SECRET_KEY") or "").strip()
    if not jwt_secret:
        raise IngestorConnectionError("JWT_SECRET_KEY is required to decrypt Gmail refresh tokens")

    dedicated = (os.environ.get("GMAIL_TOKEN_ENCRYPTION_KEY") or "").strip() or None
    fernet = build_gmail_token_fernet(jwt_secret_key=jwt_secret, gmail_token_encryption_key=dedicated)
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeError) as exc:
        raise IngestorConnectionError("Gmail refresh token could not be decrypted") from exc


def resolve_google_client_credentials() -> tuple[str, str]:
    """Return the Google OAuth client the API used to issue per-user refresh tokens.

    A refresh token only works with the client that issued it. The API prefers
    ``GOOGLE_OAUTH_CLIENT_ID/SECRET`` and falls back to ``GMAIL_CLIENT_ID/SECRET``
    (see ``papita_txnsapi.config.settings``); the worker mirrors that order so both
    sides always pick the same client.

    Returns:
        ``(client_id, client_secret)`` for the first complete pair.

    Raises:
        IngestorConnectionError: When neither pair is fully configured.
    """
    for id_key, secret_key in (
        ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"),
        ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET"),
    ):
        client_id = (os.environ.get(id_key) or "").strip()
        client_secret = (os.environ.get(secret_key) or "").strip()
        if client_id and client_secret:
            return client_id, client_secret
    raise IngestorConnectionError(
        "Google OAuth client credentials are required for per-user Gmail access "
        "(set GOOGLE_OAUTH_CLIENT_ID/SECRET or GMAIL_CLIENT_ID/SECRET)"
    )


def gmail_settings_for_refresh_token(refresh_token: str) -> GmailSettings:
    """Build Gmail settings that use this owner's refresh token.

    ``token_file`` is forced empty so a shared ``GMAIL_TOKEN_FILE`` cannot
    override the per-user token.

    Args:
        refresh_token: Decrypted OAuth refresh token.

    Returns:
        Settings ready for ``GmailSource``.

    Raises:
        IngestorConnectionError: When the Google client id or secret is unset.
    """
    client_id, client_secret = resolve_google_client_credentials()

    token_uri = (os.environ.get("GMAIL_TOKEN_URI") or "").strip() or _DEFAULT_TOKEN_URI
    processed_label = (os.environ.get("GMAIL_PROCESSED_LABEL") or "").strip() or _DEFAULT_PROCESSED_LABEL
    return GmailSettings(
        client_id=client_id,
        client_secret=client_secret,
        refresh_token=refresh_token,
        token_uri=token_uri,
        processed_label=processed_label,
        token_file=None,
    )


def store_refresh_token_if_rotated(
    *,
    connection: IngestionConnectionDTO,
    owner: object,
    connection_service: object,
    previous_refresh_token: str,
    refresh_token: str,
) -> bool:
    """Persist ``refresh_token`` when Google rotated it during an access refresh.

    Args:
        connection: Connection row whose ciphertext is being replaced.
        owner: Tenant owner expected by ``connection_service.set_gmail_credentials``.
        connection_service: Service with ``set_gmail_credentials``.
        previous_refresh_token: Refresh token that was just used.
        refresh_token: Refresh token returned by the token endpoint.

    Returns:
        True when a new ciphertext was stored.
    """
    rotated = refresh_token.strip()
    if not rotated or rotated == previous_refresh_token.strip():
        return False
    setter = getattr(connection_service, "set_gmail_credentials", None)
    if not callable(setter):
        logger.warning("Gmail refresh token rotated but no connection service can store it")
        return False

    jwt_secret = (os.environ.get("JWT_SECRET_KEY") or "").strip()
    if not jwt_secret:
        raise IngestorConnectionError("JWT_SECRET_KEY is required to encrypt a rotated Gmail refresh token")
    dedicated = (os.environ.get("GMAIL_TOKEN_ENCRYPTION_KEY") or "").strip() or None
    encrypted = (
        build_gmail_token_fernet(jwt_secret_key=jwt_secret, gmail_token_encryption_key=dedicated)
        .encrypt(rotated.encode("utf-8"))
        .decode("ascii")
    )
    setter(
        owner=owner,
        connected_email=connection.gmail_connected_email,
        encrypted_refresh_token=encrypted,
        access_enabled=bool(connection.gmail_access_enabled),
    )
    logger.info("Stored rotated Gmail refresh token owner_id=%s", connection.owner_id)
    return True


def gmail_settings_for_connection(connection: IngestionConnectionDTO) -> GmailSettings:
    """Decrypt ``connection`` and return Gmail settings for that mailbox.

    Args:
        connection: Enabled Gmail connection for one owner.

    Returns:
        Settings whose refresh token belongs to ``connection.owner_id``.
    """
    refresh_token = refresh_token_from_connection(connection)
    logger.info("Using per-user Gmail credentials owner_id=%s", connection.owner_id)
    return gmail_settings_for_refresh_token(refresh_token)


__all__ = [
    "gmail_settings_for_connection",
    "gmail_settings_for_refresh_token",
    "refresh_token_from_connection",
    "resolve_google_client_credentials",
    "store_refresh_token_if_rotated",
]
