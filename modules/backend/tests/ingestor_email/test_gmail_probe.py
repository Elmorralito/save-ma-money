"""Unit tests for the read-only live Gmail reachability probe (no network)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import httplib2
import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

from papita_ingestor_core.errors import IngestorConnectionError
from papita_ingestor_email import gmail_probe
from papita_ingestor_email.gmail_probe import GmailProbeErrorCode, GmailProbeState, probe_gmail_connection
from papita_txnsmodel.access.ingestion.dto import IngestionConnectionDTO


def _connection(*, access: bool = True, token: str | None = "ciphertext") -> IngestionConnectionDTO:
    return IngestionConnectionDTO(
        id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
        provider="email",
        flow_name="papita-email-ingestion",
        deployment_name="papita-email-ingestion-hourly",
        enabled=True,
        lookback_hours=24,
        gmail_access_enabled=access,
        gmail_refresh_token_enc=token,
    )


class _FakeCredentials:
    """Stands in for google.oauth2.credentials.Credentials; behaviour set per test."""

    refresh_error: Exception | None = None

    def __init__(self, **_kwargs: Any) -> None:
        pass

    def refresh(self, _request: Any) -> None:
        if _FakeCredentials.refresh_error is not None:
            raise _FakeCredentials.refresh_error


class _FakeService:
    def __init__(self, profile: dict[str, Any] | Exception) -> None:
        self._profile = profile

    def users(self) -> _FakeService:
        return self

    def getProfile(self, userId: str) -> _FakeService:  # noqa: N802  # mirrors googleapiclient naming
        assert userId == "me"
        return self

    def execute(self) -> dict[str, Any]:
        if isinstance(self._profile, Exception):
            raise self._profile
        return self._profile


@pytest.fixture(autouse=True)
def _reset_fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with a successful refresh and a fake settings object; tests override as needed."""
    _FakeCredentials.refresh_error = None
    gmail_probe.clear_probe_cache()
    monkeypatch.setattr(gmail_probe, "Credentials", _FakeCredentials)
    monkeypatch.setattr(gmail_probe, "refresh_token_from_connection", lambda _conn: "plain-refresh-token")
    monkeypatch.setattr(
        gmail_probe,
        "gmail_settings_for_refresh_token",
        lambda token: SimpleNamespace(
            refresh_token=token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id="client-id",
            client_secret="client-secret",
        ),
    )


def _patch_build(monkeypatch: pytest.MonkeyPatch, profile: dict[str, Any] | Exception) -> None:
    monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: _FakeService(profile))


def test_no_connection_is_not_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing connection row reports not_connected without touching Google."""
    monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: pytest.fail("Google must not be called"))

    result = probe_gmail_connection(None)

    assert result.state is GmailProbeState.NOT_CONNECTED
    assert result.access_enabled is False
    assert result.error_code is None


def test_connection_without_token_is_not_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    """A row that never completed OAuth has no token and is not connected."""
    monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: pytest.fail("Google must not be called"))

    result = probe_gmail_connection(_connection(token=None))

    assert result.state is GmailProbeState.NOT_CONNECTED


def test_access_off_reports_disabled_without_calling_google(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail-closed: when the owner turned access off, the probe must not contact Gmail."""
    monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: pytest.fail("Google must not be called"))

    result = probe_gmail_connection(_connection(access=False))

    assert result.state is GmailProbeState.DISABLED
    assert result.access_enabled is False


def test_successful_profile_reports_ok_with_normalized_mailbox(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refreshed token plus a profile response is the only path to ok."""
    _patch_build(monkeypatch, {"emailAddress": "Owner@Example.COM"})

    result = probe_gmail_connection(_connection())

    assert result.state is GmailProbeState.OK
    assert result.access_enabled is True
    assert result.error_code is None
    assert result.mailbox_email == "owner@example.com"


def test_undecryptable_token_reports_token_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A token that fails Fernet decryption is reported without leaking the ciphertext."""

    def _raise(_conn: IngestionConnectionDTO) -> str:
        raise IngestorConnectionError("Stored Gmail token could not be decrypted")

    monkeypatch.setattr(gmail_probe, "refresh_token_from_connection", _raise)

    result = probe_gmail_connection(_connection())

    assert result.state is GmailProbeState.ERROR
    assert result.error_code is GmailProbeErrorCode.TOKEN_UNREADABLE
    assert "ciphertext" not in (result.message or "")


def test_missing_google_client_reports_client_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing Google client credentials on the worker/API is a configuration error, not a revoked grant."""

    def _raise(_token: str) -> None:
        raise IngestorConnectionError("Google OAuth client id/secret are not configured")

    monkeypatch.setattr(gmail_probe, "gmail_settings_for_refresh_token", _raise)

    result = probe_gmail_connection(_connection())

    assert result.error_code is GmailProbeErrorCode.CLIENT_NOT_CONFIGURED


def test_revoked_grant_reports_invalid_grant(monkeypatch: pytest.MonkeyPatch) -> None:
    """Google's invalid_grant means the owner must reconnect."""
    _FakeCredentials.refresh_error = RefreshError("invalid_grant: Token has been expired or revoked.")
    monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: pytest.fail("Google must not be called"))

    result = probe_gmail_connection(_connection())

    assert result.state is GmailProbeState.ERROR
    assert result.error_code is GmailProbeErrorCode.INVALID_GRANT


def test_client_mismatch_reports_client_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """invalid_client on refresh means this server's client does not match the token's client."""
    _FakeCredentials.refresh_error = RefreshError("invalid_client: Unauthorized")

    result = probe_gmail_connection(_connection())

    assert result.error_code is GmailProbeErrorCode.CLIENT_NOT_CONFIGURED


def test_refresh_error_message_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Google error text may echo secrets; the stored message must be redacted."""
    _FakeCredentials.refresh_error = RefreshError("unexpected failure refresh_token=super-secret-value")

    result = probe_gmail_connection(_connection())

    assert result.error_code is GmailProbeErrorCode.AUTH_FAILED
    assert "super-secret-value" not in (result.message or "")


def test_api_not_enabled_reports_api_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """403 accessNotConfigured means the Gmail API is off on the Google Cloud project."""
    body = b'{"error": {"code": 403, "errors": [{"reason": "accessNotConfigured"}]}}'
    exc = HttpError(httplib2.Response({"status": 403}), body)
    _patch_build(monkeypatch, exc)

    result = probe_gmail_connection(_connection())

    assert result.state is GmailProbeState.ERROR
    assert result.error_code is GmailProbeErrorCode.API_DISABLED


def test_insufficient_scope_reports_insufficient_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """403 insufficientPermissions means the granted token lacks the Gmail scope."""
    body = b'{"error": {"code": 403, "errors": [{"reason": "insufficientPermissions"}]}}'
    _patch_build(monkeypatch, HttpError(httplib2.Response({"status": 403}), body))

    result = probe_gmail_connection(_connection())

    assert result.error_code is GmailProbeErrorCode.INSUFFICIENT_SCOPE


def test_unauthorized_reports_auth_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """401 from Gmail maps to auth_failed."""
    _patch_build(monkeypatch, HttpError(httplib2.Response({"status": 401}), b"{}"))

    result = probe_gmail_connection(_connection())

    assert result.error_code is GmailProbeErrorCode.AUTH_FAILED


def test_other_http_error_reports_unknown_with_status_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unclassified HTTP errors expose the status code, not the raw Google body."""
    _patch_build(monkeypatch, HttpError(httplib2.Response({"status": 500}), b"internal secret detail"))

    result = probe_gmail_connection(_connection())

    assert result.error_code is GmailProbeErrorCode.UNKNOWN
    assert "internal secret detail" not in (result.message or "")
    assert "500" in (result.message or "")


def _counting_build(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []

    def _build(*_a: Any, **_k: Any) -> _FakeService:
        calls.append(1)
        return _FakeService({"emailAddress": "owner@example.com"})

    monkeypatch.setattr(gmail_probe, "build", _build)
    return calls


def test_cached_probe_reuses_recent_live_result(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated status checks inside the TTL do not call Google again."""
    calls = _counting_build(monkeypatch)
    connection = _connection()

    first = gmail_probe.probe_gmail_connection_cached(connection)
    second = gmail_probe.probe_gmail_connection_cached(connection)

    assert first.state is GmailProbeState.OK
    assert second is first
    assert len(calls) == 1


def test_cached_probe_rechecks_after_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new sealed token (reconnect) bypasses the cached verdict."""
    calls = _counting_build(monkeypatch)
    connection = _connection(token="ciphertext-a")
    gmail_probe.probe_gmail_connection_cached(connection)

    reconnected = connection.model_copy(update={"gmail_refresh_token_enc": "ciphertext-b"})
    gmail_probe.probe_gmail_connection_cached(reconnected)

    assert len(calls) == 2


def test_cached_probe_reflects_disabled_access_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turning access off is reported at once even if an OK result is cached."""
    _counting_build(monkeypatch)
    connection = _connection()
    assert gmail_probe.probe_gmail_connection_cached(connection).state is GmailProbeState.OK

    disabled = connection.model_copy(update={"gmail_access_enabled": False})

    assert gmail_probe.probe_gmail_connection_cached(disabled).state is GmailProbeState.DISABLED


def test_cached_probe_expires_after_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """An expired entry triggers a fresh live check."""
    calls = _counting_build(monkeypatch)
    connection = _connection()

    gmail_probe.probe_gmail_connection_cached(connection, ttl_seconds=0)
    gmail_probe.probe_gmail_connection_cached(connection, ttl_seconds=0)

    assert len(calls) == 2
