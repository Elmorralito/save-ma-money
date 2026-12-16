"""Fernet helpers for per-user Gmail refresh tokens.

The API encrypts tokens at OAuth callback time. The hourly ingestion worker
decrypts them with the same key derivation. Ciphertext never belongs in logs
or run-status rows.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def build_gmail_token_fernet(*, jwt_secret_key: str, gmail_token_encryption_key: str | None = None) -> MultiFernet:
    """Build the Fernet stack used to seal Gmail refresh tokens.

    Prefers ``GMAIL_TOKEN_ENCRYPTION_KEY`` when set. Otherwise derives a
    purpose-bound key via HKDF-SHA256 from ``JWT_SECRET_KEY``. Older keys stay as
    decryption-only fallbacks so existing rows still open: the HKDF key derived from
    ``JWT_SECRET_KEY`` (rows sealed before a dedicated key was configured) and the
    legacy SHA-256 key.

    Args:
        jwt_secret_key: Application JWT secret. Required even when a dedicated
            Gmail key is configured, because the legacy Fernet is retained.
        gmail_token_encryption_key: Optional dedicated IKM. Blank strings are
            treated as unset.

    Returns:
        MultiFernet that encrypts with the primary key and decrypts any listed key.
    """
    dedicated = (gmail_token_encryption_key or "").strip()
    keys = [_hkdf_fernet(dedicated)] if dedicated else []
    keys.append(_hkdf_fernet(jwt_secret_key))
    legacy_digest = hashlib.sha256(jwt_secret_key.encode("utf-8")).digest()
    keys.append(Fernet(base64.urlsafe_b64encode(legacy_digest)))
    return MultiFernet(keys)


def _hkdf_fernet(ikm: str) -> Fernet:
    """Derive the purpose-bound Gmail token Fernet key from ``ikm`` via HKDF-SHA256."""
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"papita-gmail-oauth-v1",
        info=b"papita:gmail-refresh-token:v1",
    ).derive(ikm.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(derived))


__all__ = ["build_gmail_token_fernet"]
