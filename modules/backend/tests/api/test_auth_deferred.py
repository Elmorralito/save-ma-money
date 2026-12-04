"""Tests for local-auth session renewal and logout."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from auth_helpers import VALID_PASSWORD, make_user
from fastapi.testclient import TestClient

from papita_txnsapi.config.settings import get_settings


def test_refresh_without_session_returns_401(client: TestClient) -> None:
    response = client.post("/api/v1/auth/refresh", json={})
    assert response.status_code == 401


def test_refresh_reissues_access_token_inside_session_cap(users_client: tuple[TestClient, object]) -> None:
    client, mock_service = users_client
    user = make_user()
    mock_service.verify_credentials.return_value = user  # type: ignore[attr-defined]

    login = client.post(
        "/api/v1/auth/login",
        data={"username": "johndoe", "password": VALID_PASSWORD},
    )
    assert login.status_code == 200
    first = login.json()["access_token"]
    settings = get_settings()
    first_claims = jwt.decode(first, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])

    refreshed = client.post("/api/v1/auth/refresh", json={}, headers={"X-Requested-With": "fetch"})
    assert refreshed.status_code == 200
    body = refreshed.json()
    assert body["access_token"]
    assert body["refresh_token"] is None
    decoded = jwt.decode(body["access_token"], settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    assert decoded["session_exp"] == first_claims["session_exp"]
    assert decoded["sub"] == str(user.id)
    assert int(decoded["session_exp"]) >= int(decoded["exp"])
    assert "papita_access_token=" in refreshed.headers.get("set-cookie", "")


def test_refresh_accepts_expired_access_token_until_session_cap(client: TestClient) -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "550e8400-e29b-41d4-a716-446655440000",
            "exp": now - timedelta(minutes=5),
            "iat": now - timedelta(hours=2),
            "type": settings.JWT_TOKEN_TYPE,
            "session_exp": int((now + timedelta(days=1)).timestamp()),
            "sid": "session-id-under-test",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    client.cookies.set("papita_access_token", token)

    refreshed = client.post("/api/v1/auth/refresh", headers={"X-Requested-With": "fetch"})
    assert refreshed.status_code == 200
    decoded = jwt.decode(
        refreshed.json()["access_token"],
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    assert decoded["sub"] == "550e8400-e29b-41d4-a716-446655440000"
    assert int(decoded["session_exp"]) == int((now + timedelta(days=1)).timestamp())
    assert decoded["sid"] == "session-id-under-test"


def test_refresh_rejects_token_past_session_cap(client: TestClient) -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "550e8400-e29b-41d4-a716-446655440000",
            "exp": now - timedelta(days=2),
            "iat": now - timedelta(days=8),
            "type": settings.JWT_TOKEN_TYPE,
            "session_exp": int((now - timedelta(hours=1)).timestamp()),
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    client.cookies.set("papita_access_token", token)

    refreshed = client.post("/api/v1/auth/refresh", headers={"X-Requested-With": "fetch"})
    assert refreshed.status_code == 401


def test_logout_without_session_is_idempotent_204(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": "dummy-refresh", "access_token": "dummy-access"},
    )
    assert response.status_code == 204
    assert "Max-Age=0" in response.headers.get("set-cookie", "")
