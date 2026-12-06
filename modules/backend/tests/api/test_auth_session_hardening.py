"""Regression tests for the auth audit: password gate, Google link refusal, secrets, and logout revocation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from auth_helpers import VALID_PASSWORD, make_user
from cryptography.fernet import InvalidToken
from fastapi.testclient import TestClient

from papita_txnsapi.config.settings import Settings, get_settings
from papita_txnsapi.core.security import AuthSecurityManager
from papita_txnsapi.dependencies.auth import AUTH_ACCESS_COOKIE
from papita_txnsapi.routers.v1.auth import GoogleAccountLinkRefusedError, _provision_google_user
from papita_txnsmodel.security.gmail_token_crypto import build_gmail_token_fernet

_FETCH = {"X-Requested-With": "fetch"}
_GOOGLE_PROFILE = {"email": "johndoe@example.com", "email_verified": True, "sub": "google-sub-1", "name": "John"}


def _login(client: TestClient, mock_service: MagicMock) -> tuple[str, object]:
    user = make_user()
    mock_service.verify_credentials.return_value = user
    mock_service.get_owner.return_value = user
    login = client.post("/api/v1/auth/login", data={"username": "johndoe", "password": VALID_PASSWORD})
    assert login.status_code == 200
    return login.json()["access_token"], user


def test_password_auth_disabled_rejects_register_and_login(
    users_client: tuple[TestClient, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, mock_service = users_client
    monkeypatch.setenv("PASSWORD_AUTH_ENABLED", "false")
    get_settings.cache_clear()

    register = client.post(
        "/api/v1/auth/register",
        json={"email": "attacker@example.com", "password": VALID_PASSWORD, "username": "attacker"},
    )
    login = client.post("/api/v1/auth/login", data={"username": "johndoe", "password": VALID_PASSWORD})

    assert register.status_code == 403
    assert login.status_code == 403
    mock_service.register.assert_not_called()
    mock_service.verify_credentials.assert_not_called()


def test_google_sign_in_refuses_password_account_when_password_auth_enabled() -> None:
    users_service = MagicMock()
    users_service.get_by_email.return_value = make_user(email="johndoe@example.com")

    with pytest.raises(GoogleAccountLinkRefusedError):
        _provision_google_user(users_service, dict(_GOOGLE_PROFILE), password_auth_enabled=True)


def test_google_sign_in_opens_existing_account_when_password_auth_disabled() -> None:
    users_service = MagicMock()
    existing = make_user(email="johndoe@example.com")
    users_service.get_by_email.return_value = existing

    assert _provision_google_user(users_service, dict(_GOOGLE_PROFILE), password_auth_enabled=False) is existing


def test_google_sign_in_rejects_unverified_email() -> None:
    users_service = MagicMock()
    profile = {**_GOOGLE_PROFILE, "email_verified": False}

    with pytest.raises(ValueError, match="unverified"):
        _provision_google_user(users_service, profile, password_auth_enabled=False)
    users_service.get_by_email.assert_not_called()


def test_production_settings_reject_placeholder_jwt_secret() -> None:
    with pytest.raises(ValueError, match="placeholder"):
        Settings(
            DEBUG=False,
            JWT_SECRET_KEY="replace-me-with-a-long-random-secret-value",
            GMAIL_TOKEN_ENCRYPTION_KEY="dedicated-" + uuid.uuid4().hex,
        )


def test_production_settings_require_dedicated_gmail_token_key() -> None:
    with pytest.raises(ValueError, match="GMAIL_TOKEN_ENCRYPTION_KEY"):
        Settings(DEBUG=False, JWT_SECRET_KEY="jwt-secret-" + uuid.uuid4().hex, GMAIL_TOKEN_ENCRYPTION_KEY="")


def test_production_settings_reject_placeholder_gmail_token_key() -> None:
    with pytest.raises(ValueError, match="placeholder"):
        Settings(
            DEBUG=False,
            JWT_SECRET_KEY="jwt-secret-" + uuid.uuid4().hex,
            GMAIL_TOKEN_ENCRYPTION_KEY="replace-with-different-long-random-secret",
        )


def test_gmail_tokens_sealed_before_dedicated_key_still_decrypt() -> None:
    jwt_secret = "jwt-secret-" + uuid.uuid4().hex
    legacy = build_gmail_token_fernet(jwt_secret_key=jwt_secret).encrypt(b"refresh-token")

    rotated = build_gmail_token_fernet(jwt_secret_key=jwt_secret, gmail_token_encryption_key="dedicated-key")
    assert rotated.decrypt(legacy) == b"refresh-token"

    sealed_with_dedicated = rotated.encrypt(b"refresh-token")
    with pytest.raises(InvalidToken):
        build_gmail_token_fernet(jwt_secret_key=jwt_secret).decrypt(sealed_with_dedicated)


def test_issued_tokens_carry_session_id_preserved_on_refresh(users_client: tuple[TestClient, MagicMock]) -> None:
    client, mock_service = users_client
    token, _user = _login(client, mock_service)
    settings = get_settings()
    first = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    assert isinstance(first.get("sid"), str) and len(first["sid"]) >= 16

    refreshed = client.post("/api/v1/auth/refresh", headers=_FETCH)
    assert refreshed.status_code == 200
    second = jwt.decode(refreshed.json()["access_token"], settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    assert second["sid"] == first["sid"]


def test_refresh_refuses_legacy_token_without_session_id(client: TestClient) -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    legacy = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "exp": now + timedelta(minutes=5),
            "iat": now,
            "type": settings.JWT_TOKEN_TYPE,
            "session_exp": int((now + timedelta(days=1)).timestamp()),
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    client.cookies.set(AUTH_ACCESS_COOKIE, legacy)

    assert client.post("/api/v1/auth/refresh", headers=_FETCH).status_code == 401


def test_logout_revokes_session_for_api_calls_and_renewal(users_client: tuple[TestClient, MagicMock]) -> None:
    client, mock_service = users_client
    token, _user = _login(client, mock_service)
    bearer = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 200

    logout = client.post("/api/v1/auth/logout", headers=_FETCH)
    assert logout.status_code == 204

    # A copy of the token taken before logout must stop working everywhere.
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401
    client.cookies.set(AUTH_ACCESS_COOKIE, token)
    assert client.post("/api/v1/auth/refresh", headers=_FETCH).status_code == 401


def test_logout_of_one_session_keeps_other_sessions(users_client: tuple[TestClient, MagicMock]) -> None:
    client, mock_service = users_client
    _token, user = _login(client, mock_service)
    other = AuthSecurityManager(get_settings()).issue_access_token(str(user.id)).access_token

    assert client.post("/api/v1/auth/logout", headers=_FETCH).status_code == 204

    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {other}"}).status_code == 200
