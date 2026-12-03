"""Unit tests for per-user Gmail client resolution in the ingestion worker."""

from __future__ import annotations

import pytest

from papita_ingestor_core.errors import IngestorConnectionError
from papita_ingestor_email.gmail_credentials import (
    gmail_settings_for_refresh_token,
    resolve_google_client_credentials,
)

_ENV_KEYS = (
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GMAIL_CLIENT_ID",
    "GMAIL_CLIENT_SECRET",
    "GMAIL_TOKEN_FILE",
)


@pytest.fixture(autouse=True)
def _clean_google_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test without Google client env so precedence is explicit."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_resolve_prefers_google_oauth_pair_like_the_api(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker must use the client that issued the refresh token (API order)."""
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "google-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "google-secret")
    monkeypatch.setenv("GMAIL_CLIENT_ID", "gmail-id")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "gmail-secret")

    assert resolve_google_client_credentials() == ("google-id", "google-secret")


def test_resolve_falls_back_to_gmail_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    """GMAIL_* alone keeps working for existing deployments."""
    monkeypatch.setenv("GMAIL_CLIENT_ID", "gmail-id")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "gmail-secret")

    assert resolve_google_client_credentials() == ("gmail-id", "gmail-secret")


def test_resolve_does_not_mix_halves_of_different_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    """An incomplete GOOGLE pair must not borrow the GMAIL secret (would be invalid_client)."""
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "google-id")
    monkeypatch.setenv("GMAIL_CLIENT_ID", "gmail-id")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "gmail-secret")

    assert resolve_google_client_credentials() == ("gmail-id", "gmail-secret")


def test_resolve_raises_when_no_client_configured() -> None:
    """Missing client material is a clear connection error, not a KeyError."""
    with pytest.raises(IngestorConnectionError, match="GOOGLE_OAUTH_CLIENT_ID"):
        resolve_google_client_credentials()


def test_settings_for_refresh_token_uses_google_oauth_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    """Per-user settings carry the resolved client and force an empty token_file."""
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "google-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "google-secret")
    monkeypatch.setenv("GMAIL_TOKEN_FILE", "/tmp/shared-token.json")

    settings = gmail_settings_for_refresh_token("rt-owner")

    assert settings.client_id == "google-id"
    assert settings.client_secret == "google-secret"
    assert settings.refresh_token == "rt-owner"
    assert settings.token_file is None
