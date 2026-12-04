"""Unit tests for Gmail credential, probe-cache, and cron edge paths (Codecov patch gaps, no network)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from google.auth.exceptions import TransportError
from hatchet_sdk import EmptyModel, NonRetryableException

from papita_ingestor_core.errors import IngestorConnectionError
from papita_ingestor_email import gmail_credentials, gmail_probe, orchestrator
from papita_ingestor_email.flow_settings import EmailFlowSettings
from papita_ingestor_email.gmail_probe import GmailProbeErrorCode, GmailProbeState
from papita_txnsmodel.access.ingestion.dto import IngestionConnectionDTO

_JWT_SECRET = "test-jwt-secret-key-minimum-32-characters"


def _connection(*, token: str | None = "ciphertext", owner: uuid.UUID | None = None) -> IngestionConnectionDTO:
    return IngestionConnectionDTO(
        id=uuid.uuid4(),
        owner_id=owner or uuid.uuid4(),
        provider="email",
        flow_name="papita-email-ingestion",
        deployment_name="papita-email-ingestion-hourly",
        enabled=True,
        lookback_hours=24,
        gmail_access_enabled=True,
        gmail_refresh_token_enc=token,
    )


class _FakeCredentials:
    refresh_error: Exception | None = None

    def __init__(self, **_kwargs: Any) -> None:
        pass

    def refresh(self, _request: Any) -> None:
        if _FakeCredentials.refresh_error is not None:
            raise _FakeCredentials.refresh_error


class _FakeService:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def users(self) -> _FakeService:
        return self

    def getProfile(self, userId: str) -> _FakeService:  # noqa: N802  # mirrors googleapiclient naming
        assert userId == "me"
        return self

    def execute(self) -> dict[str, Any]:
        raise self._error


@pytest.fixture(autouse=True)
def _reset_probe_state(monkeypatch: pytest.MonkeyPatch) -> None:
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


class TestProbeNetworkErrors:
    """Transport failures must map to NETWORK_ERROR, never leak as unhandled exceptions."""

    def test_refresh_transport_error_is_network_error(self) -> None:
        _FakeCredentials.refresh_error = TransportError("token endpoint unreachable")

        result = gmail_probe.probe_gmail_connection(_connection())

        assert result.state is GmailProbeState.ERROR
        assert result.error_code is GmailProbeErrorCode.NETWORK_ERROR

    @pytest.mark.parametrize("error", [TransportError("reset"), OSError("connection reset")])
    def test_profile_call_transport_failure_is_network_error(
        self, monkeypatch: pytest.MonkeyPatch, error: Exception
    ) -> None:
        monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: _FakeService(error))

        result = gmail_probe.probe_gmail_connection(_connection())

        assert result.state is GmailProbeState.ERROR
        assert result.error_code is GmailProbeErrorCode.NETWORK_ERROR
        assert result.mailbox_email is None


class TestProbeCache:
    """probe_gmail_connection_cached reuses live results only within its TTL and stays bounded."""

    @pytest.fixture
    def counting_probe(self, monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID]:
        calls: list[uuid.UUID] = []

        def _fake(connection: IngestionConnectionDTO | None) -> gmail_probe.GmailProbeResult:
            calls.append(connection.owner_id if connection else uuid.UUID(int=0))
            return gmail_probe.GmailProbeResult(state=GmailProbeState.OK, access_enabled=True, mailbox_email=None)

        monkeypatch.setattr(gmail_probe, "probe_gmail_connection", _fake)
        return calls

    def test_second_call_within_ttl_is_served_from_cache(self, counting_probe: list[uuid.UUID]) -> None:
        connection = _connection()

        gmail_probe.probe_gmail_connection_cached(connection, ttl_seconds=60)
        gmail_probe.probe_gmail_connection_cached(connection, ttl_seconds=60)

        assert len(counting_probe) == 1

    def test_expired_entry_is_probed_again(self, counting_probe: list[uuid.UUID]) -> None:
        connection = _connection()

        gmail_probe.probe_gmail_connection_cached(connection, ttl_seconds=0)
        gmail_probe.probe_gmail_connection_cached(connection, ttl_seconds=0)

        assert len(counting_probe) == 2

    def test_full_cache_is_cleared_before_inserting(
        self, counting_probe: list[uuid.UUID], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gmail_probe, "_PROBE_CACHE_MAX_ENTRIES", 1)
        first = _connection()
        second = _connection()

        gmail_probe.probe_gmail_connection_cached(first, ttl_seconds=60)
        gmail_probe.probe_gmail_connection_cached(second, ttl_seconds=60)

        assert set(gmail_probe._probe_cache) == {gmail_probe._probe_cache_key(second)}  # noqa: SLF001

    def test_short_circuit_outcomes_skip_the_cache(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Uses the real probe: a missing connection is answered without Google and never cached.
        monkeypatch.setattr(gmail_probe, "build", lambda *_a, **_k: pytest.fail("Google must not be called"))

        result = gmail_probe.probe_gmail_connection_cached(None, ttl_seconds=60)

        assert result.state is GmailProbeState.NOT_CONNECTED
        assert gmail_probe._probe_cache == {}  # noqa: SLF001


class TestRefreshTokenDecryption:
    """refresh_token_from_connection fails closed on missing or unreadable material."""

    def test_missing_ciphertext_raises(self) -> None:
        with pytest.raises(IngestorConnectionError, match="missing"):
            gmail_credentials.refresh_token_from_connection(_connection(token=None))

    def test_missing_jwt_secret_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

        with pytest.raises(IngestorConnectionError, match="JWT_SECRET_KEY"):
            gmail_credentials.refresh_token_from_connection(_connection(token="not-a-real-token"))

    def test_garbage_ciphertext_raises_without_echoing_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("JWT_SECRET_KEY", _JWT_SECRET)
        monkeypatch.delenv("GMAIL_TOKEN_ENCRYPTION_KEY", raising=False)

        with pytest.raises(IngestorConnectionError, match="could not be decrypted") as excinfo:
            gmail_credentials.refresh_token_from_connection(_connection(token="garbage-ciphertext"))

        assert "garbage-ciphertext" not in str(excinfo.value)


class TestRotatedRefreshTokenStorage:
    """store_refresh_token_if_rotated must only persist when it can do so safely."""

    def test_service_without_setter_returns_false(self) -> None:
        stored = gmail_credentials.store_refresh_token_if_rotated(
            connection=_connection(),
            owner=object(),
            connection_service=object(),
            previous_refresh_token="old-token",
            refresh_token="new-token",
        )

        assert stored is False

    def test_missing_jwt_secret_on_rotation_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
        service = MagicMock()

        with pytest.raises(IngestorConnectionError, match="encrypt a rotated"):
            gmail_credentials.store_refresh_token_if_rotated(
                connection=_connection(),
                owner=object(),
                connection_service=service,
                previous_refresh_token="old-token",
                refresh_token="new-token",
            )
        service.set_gmail_credentials.assert_not_called()

    def test_rotated_token_is_encrypted_before_storage(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("JWT_SECRET_KEY", _JWT_SECRET)
        monkeypatch.delenv("GMAIL_TOKEN_ENCRYPTION_KEY", raising=False)
        service = MagicMock()
        connection = _connection()

        stored = gmail_credentials.store_refresh_token_if_rotated(
            connection=connection,
            owner=object(),
            connection_service=service,
            previous_refresh_token="old-token",
            refresh_token="new-token",
        )

        assert stored is True
        kwargs = service.set_gmail_credentials.call_args.kwargs
        assert kwargs["encrypted_refresh_token"] != "new-token"
        assert "new-token" not in kwargs["encrypted_refresh_token"]


class TestLoadDueGmailConnections:
    """The cron loader establishes its database and delegates to the status service."""

    def test_loader_uses_database_and_enabled_connections(self, monkeypatch: pytest.MonkeyPatch) -> None:
        established: list[bool] = []
        expected = [_connection()]

        class _FakeService:
            def list_gmail_enabled_connections(self) -> list[IngestionConnectionDTO]:
                return expected

        monkeypatch.setattr(
            "papita_ingestor_email.runtime.establish_database_from_env",
            lambda require: established.append(require),
        )
        monkeypatch.setattr("papita_txnsmodel.services.ingestion_status.IngestionConnectionService", _FakeService)

        assert orchestrator.load_due_gmail_connections() == expected
        assert established == [True]


class TestCronTaskGuards:
    """The cron worker refuses to run when the child task was never registered."""

    def test_missing_ingest_task_is_non_retryable(self) -> None:
        hatchet = MagicMock()
        registered: list[Any] = []

        def _task(**_kwargs: Any) -> Any:
            def _decorator(fn: Any) -> Any:
                registered.append(fn)
                return fn

            return _decorator

        hatchet.task.side_effect = _task
        orchestrator.build_email_ingest_cron_task(
            hatchet,
            settings=EmailFlowSettings(owner_id=uuid.uuid4()),
            ingest_task=None,
            list_connections=lambda: [],
        )

        with pytest.raises(NonRetryableException, match="not registered"):
            registered[0](EmptyModel(), MagicMock())
