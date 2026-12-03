"""Email Prefect flow wiring (PPT-082 / #176) — mocked source/bridge; H1=B FK disposition."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from papita_ingestor_core.parsers.base import BaseRecordParser
from papita_ingestor_core.sources.base import BaseIngestorSource
from papita_ingestor_core.types.records import FetchFilter, ParsedRecord, RawRecord
from papita_ingestor_email.flow_settings import EmailFlowSettings
from papita_ingestor_email.flows.email_flow import build_email_runner, default_fetch_filter
from papita_ingestor_email.owner import users_dto_for_owner_id
from papita_ingestor_email.wiring import EmailFlowDeps
from papita_txnsmodel.access.users.dto import UsersDTO
from papita_txnsmodel.model.enums import IngestionSource, TransactionKind


class _FakeBridge:
    def __init__(self) -> None:
        self.ingests: list[dict] = []
        self.dead_letters: list[dict] = []

    def ingest_transaction(self, *, owner: UsersDTO, request: object, **kwargs: object) -> object:
        self.ingests.append({"owner": owner, "request": request, "kwargs": kwargs})
        return SimpleNamespace(outcome="created", transaction=None, provenance=None)

    def record_dead_letter(self, *, owner: UsersDTO, **kwargs: object) -> dict:
        payload = {"owner": owner, **kwargs}
        self.dead_letters.append(payload)
        return payload


class _FakeSource(BaseIngestorSource):
    registry_id = "fake-gmail"

    def __init__(self, records: list[RawRecord]) -> None:
        self._records = list(records)
        self.acked: list[RawRecord] = []
        self.last_filter: FetchFilter | None = None

    @property
    def source_id(self) -> str:
        return self.registry_id

    def connect(self) -> None:
        return None

    def disconnect(self) -> None:
        return None

    def fetch(self, fetch_filter: FetchFilter | None = None) -> list[RawRecord]:
        self.last_filter = fetch_filter
        records = list(self._records)
        if fetch_filter is not None and fetch_filter.limit is not None:
            records = records[: fetch_filter.limit]
        return records

    def acknowledge(self, record: RawRecord) -> None:
        self.acked.append(record)


class _CompleteFkParser(BaseRecordParser):
    """Injects complete FKs (H1=B) so persist path can be asserted without live enricher."""

    registry_id = "test-complete-fk"

    def __init__(self) -> None:
        self._from_account_id = uuid.uuid4()
        self._category_id = uuid.uuid4()

    @property
    def parser_id(self) -> str:
        return self.registry_id

    @property
    def priority(self) -> int:
        return 1000

    def can_parse(self, record: RawRecord) -> bool:
        return True

    def parse(self, record: RawRecord) -> ParsedRecord:
        return ParsedRecord(
            ingestion_source=record.ingestion_source,
            source_ref=record.source_ref,
            transaction_kind=TransactionKind.EXPENSE,
            amount=25.0,
            currency="COP",
            from_account_id=self._from_account_id,
            to_account_id=None,
            category_id=self._category_id,
            description="fk-injected",
        )


class _IncompleteFkParser(BaseRecordParser):
    """Mirrors bank parsers: FKs left None → validation → DLQ-then-ack."""

    registry_id = "test-incomplete-fk"

    @property
    def parser_id(self) -> str:
        return self.registry_id

    @property
    def priority(self) -> int:
        return 1000

    def can_parse(self, record: RawRecord) -> bool:
        return True

    def parse(self, record: RawRecord) -> ParsedRecord:
        return ParsedRecord(
            ingestion_source=record.ingestion_source,
            source_ref=record.source_ref,
            transaction_kind=TransactionKind.EXPENSE,
            amount=10.0,
            currency="COP",
            from_account_id=None,
            to_account_id=None,
            category_id=None,
            description="no-fks",
        )


def _raw(ref: str = "msg-1") -> RawRecord:
    return RawRecord(
        source_id="fake-gmail",
        source_ref=ref,
        content=b"opaque",
        ingestion_source=IngestionSource.EMAIL,
    )


def test_users_dto_for_owner_id_uses_env_uuid_only() -> None:
    owner_id = uuid.uuid4()
    owner = users_dto_for_owner_id(owner_id)
    assert owner.id == owner_id
    assert owner.email == "ingest_owner@local.invalid"
    assert owner.password is None


def test_default_fetch_filter_lookback_only_sets_since() -> None:
    settings = EmailFlowSettings(
        owner_id=uuid.uuid4(),
        lookback_hours=2,
        fetch_limit=5,
    )
    filt = default_fetch_filter(settings)
    assert filt.limit is None  # runner applies settings.fetch_limit
    assert filt.since is not None
    assert filt.since <= datetime.now(timezone.utc)


def test_runner_incomplete_fks_dead_letter_then_ack() -> None:
    """H1=B: missing FKs DLQ then ack — no live upsert claim."""
    bridge = _FakeBridge()
    source = _FakeSource([_raw("poison-1")])
    owner_id = uuid.uuid4()
    settings = EmailFlowSettings(owner_id=owner_id)
    runner = build_email_runner(
        EmailFlowDeps(
            flow_settings=settings,
            source=source,
            bridge=bridge,
            owner=users_dto_for_owner_id(owner_id),
        )
    )
    runner._parsers = [_IncompleteFkParser()]  # noqa: SLF001 — test seam
    result = runner.run()
    assert result.fetched == 1
    assert result.created == 0
    assert bridge.ingests == []
    assert len(bridge.dead_letters) == 1
    assert len(source.acked) == 1
    assert source.acked[0].source_ref == "poison-1"


def test_email_flow_applies_lookback_and_persists_injected_fks() -> None:
    """``build_email_ingestion_flow`` applies lookback and calls bridge when FKs injected."""
    bridge = _FakeBridge()
    source = _FakeSource([_raw("ok-1")])
    owner_id = uuid.uuid4()
    settings = EmailFlowSettings(
        owner_id=owner_id,
        flow_retries=0,
        lookback_hours=3,
        fetch_limit=7,
        email_senders=["notificacionesbancolombia.com"],
    )

    import papita_ingestor_email.flows.email_flow as email_flow_mod

    real_build = email_flow_mod.build_email_runner

    def _wrap_build_runner(deps=None):
        runner = real_build(deps)
        runner._parsers = [_CompleteFkParser()]  # noqa: SLF001
        return runner

    with patch.object(email_flow_mod, "build_email_runner", side_effect=_wrap_build_runner):
        flow_fn = email_flow_mod.build_email_ingestion_flow(
            deps=EmailFlowDeps(
                flow_settings=settings,
                source=source,
                bridge=bridge,
                owner=users_dto_for_owner_id(owner_id),
                establish_db=False,
                verify_owner=False,
                persist_status=False,
            )
        )
        result = flow_fn()

    assert result.fetched == 1
    assert result.created == 1
    assert len(bridge.ingests) == 1
    assert bridge.ingests[0]["owner"].id == owner_id
    assert source.last_filter is not None
    assert source.last_filter.limit == 7  # merged from settings by runner
    assert source.last_filter.since is not None


class _FakeConnectionService:
    def __init__(self) -> None:
        self.upserts: list[dict] = []

    def upsert_connection(self, *, owner: UsersDTO, request: object, **kwargs: object) -> object:
        self.upserts.append({"owner": owner, "request": request, "kwargs": kwargs})
        return SimpleNamespace(id=uuid.uuid4())


class _FakeRunService:
    def __init__(self) -> None:
        self.starts: list[dict] = []
        self.finishes: list[dict] = []
        self._run_id = uuid.uuid4()

    def start_run(self, *, owner: UsersDTO, **kwargs: object) -> object:
        self.starts.append({"owner": owner, **kwargs})
        return SimpleNamespace(id=self._run_id)

    def finish_run(self, *, owner: UsersDTO, run_id: uuid.UUID, request: object, **kwargs: object) -> object:
        self.finishes.append({"owner": owner, "run_id": run_id, "request": request, "kwargs": kwargs})
        return SimpleNamespace(id=run_id, status=getattr(request, "status", None))


def test_email_flow_persists_connection_and_run_status() -> None:
    """PPT-083: upsert connection + start/finish run around runner (allowlisted fields only)."""
    bridge = _FakeBridge()
    source = _FakeSource([_raw("ok-status-1")])
    owner_id = uuid.uuid4()
    settings = EmailFlowSettings(
        owner_id=owner_id,
        flow_retries=0,
        lookback_hours=6,
        email_senders=["notificacionesbancolombia.com"],
    )
    conn_svc = _FakeConnectionService()
    run_svc = _FakeRunService()

    import papita_ingestor_email.flows.email_flow as email_flow_mod

    real_build = email_flow_mod.build_email_runner

    def _wrap_build_runner(deps=None):
        runner = real_build(deps)
        runner._parsers = [_CompleteFkParser()]  # noqa: SLF001
        return runner

    with patch.object(email_flow_mod, "build_email_runner", side_effect=_wrap_build_runner):
        flow_fn = email_flow_mod.build_email_ingestion_flow(
            deps=EmailFlowDeps(
                flow_settings=settings,
                source=source,
                bridge=bridge,
                owner=users_dto_for_owner_id(owner_id),
                establish_db=False,
                verify_owner=False,
                connection_service=conn_svc,
                run_service=run_svc,
                persist_status=True,
            )
        )
        result = flow_fn()

    assert result.created == 1
    assert len(conn_svc.upserts) == 1
    upsert_req = conn_svc.upserts[0]["request"]
    assert upsert_req.provider == "email"
    assert upsert_req.flow_name == "papita-email-ingestion"
    assert upsert_req.deployment_name == "papita-email-ingestion-hourly"
    assert upsert_req.lookback_hours == 6
    assert not hasattr(upsert_req, "client_secret")
    assert not hasattr(upsert_req, "refresh_token")
    assert len(run_svc.starts) == 1
    assert len(run_svc.finishes) == 1
    finish_req = run_svc.finishes[0]["request"]
    assert finish_req.fetched == 1
    assert finish_req.created == 1
    assert finish_req.status.value == "SUCCEEDED"


def test_serve_email_ingestion_propagates_deployment_name_to_deps() -> None:
    """Serve arg must win for status persistence (PPT-083 audit fix)."""
    import papita_ingestor_email.flows.email_flow as email_flow_mod

    captured: dict[str, object] = {}

    def _fake_build_flow(*, deps=None, name=None):
        captured["deps"] = deps
        flow = MagicMock()
        flow.serve = MagicMock()
        captured["flow"] = flow
        return flow

    settings = EmailFlowSettings(owner_id=uuid.uuid4(), schedule_interval_minutes=15)
    with patch.object(email_flow_mod, "build_email_ingestion_flow", side_effect=_fake_build_flow):
        email_flow_mod.serve_email_ingestion(
            deps=EmailFlowDeps(flow_settings=settings, deployment_name="stale-name"),
            deployment_name="custom-hourly",
            webserver=False,
        )

    deps = captured["deps"]
    assert deps is not None
    assert deps.deployment_name == "custom-hourly"
    captured["flow"].serve.assert_called_once()
    assert captured["flow"].serve.call_args.kwargs["name"] == "custom-hourly"


def test_email_flow_skips_status_persist_when_dry_run() -> None:
    bridge = _FakeBridge()
    source = _FakeSource([_raw("dry-1")])
    owner_id = uuid.uuid4()
    settings = EmailFlowSettings(
        owner_id=owner_id,
        flow_retries=0,
        dry_run=True,
        email_senders=["notificacionesbancolombia.com"],
    )
    conn_svc = _FakeConnectionService()
    run_svc = _FakeRunService()

    import papita_ingestor_email.flows.email_flow as email_flow_mod

    real_build = email_flow_mod.build_email_runner

    def _wrap_build_runner(deps=None):
        runner = real_build(deps)
        runner._parsers = [_CompleteFkParser()]  # noqa: SLF001
        return runner

    with patch.object(email_flow_mod, "build_email_runner", side_effect=_wrap_build_runner):
        flow_fn = email_flow_mod.build_email_ingestion_flow(
            deps=EmailFlowDeps(
                flow_settings=settings,
                source=source,
                bridge=bridge,
                owner=users_dto_for_owner_id(owner_id),
                establish_db=False,
                verify_owner=False,
                connection_service=conn_svc,
                run_service=run_svc,
            )
        )
        result = flow_fn()

    assert result.dry_run_skipped == 1
    assert conn_svc.upserts == []
    assert run_svc.starts == []
    assert run_svc.finishes == []


def test_real_bridge_path_establishes_database_and_verifies_owner() -> None:
    """Default bridge wiring establishes DB and verifies owner exists."""
    owner_id = uuid.uuid4()
    settings = EmailFlowSettings(owner_id=owner_id, dry_run=False)
    db_owner = users_dto_for_owner_id(owner_id)
    with (
        patch("papita_ingestor_email.flows.email_flow.IngestionBridgeService") as bridge_cls,
        patch("papita_ingestor_email.flows.email_flow.establish_database_from_env") as establish,
        patch("papita_ingestor_email.flows.email_flow.require_owner_in_database", return_value=db_owner) as verify,
        patch("papita_ingestor_email.flows.email_flow.GmailSource") as gmail_cls,
    ):
        gmail_cls.return_value = _FakeSource([])
        bridge_cls.return_value = _FakeBridge()
        build_email_runner(EmailFlowDeps(flow_settings=settings))
        establish.assert_called_once_with(require=True)
        verify.assert_called_once_with(owner_id)


def test_default_fetch_filter_defaults_empty_and_maps_channel_filters() -> None:
    owner_id = uuid.uuid4()
    default_settings = EmailFlowSettings(owner_id=owner_id)
    default_filt = default_fetch_filter(default_settings)
    assert default_filt.extra == {}

    custom_settings = EmailFlowSettings(
        owner_id=owner_id,
        email_senders=["notificacionesbancolombia.com", "nequi.com.co"],
        email_subjects=["Alertas y Notificaciones", "Compra"],
        email_source_label="Finanzas/Bancos",
        email_query="in:inbox",
    )
    custom_filt = default_fetch_filter(custom_settings)
    assert custom_filt.extra == {
        "senders": ["notificacionesbancolombia.com", "nequi.com.co"],
        "subjects": ["Alertas y Notificaciones", "Compra"],
        "source_label": "Finanzas/Bancos",
        "q": "in:inbox",
    }


def test_flow_loads_per_user_db_connection_config_and_honors_disabled() -> None:
    from papita_ingestor_email.flows import email_flow as email_flow_mod
    from papita_txnsmodel.access.ingestion.dto import IngestionConnectionDTO

    owner_id = uuid.uuid4()
    owner = users_dto_for_owner_id(owner_id)
    db_conn = IngestionConnectionDTO(
        id=uuid.uuid4(),
        owner_id=owner_id,
        provider="email",
        flow_name="papita-email-ingestion",
        enabled=True,
        gmail_access_enabled=True,
        lookback_hours=6,
        email_senders=["chase.com", "global66.com"],
        email_subjects=["Transaction Alert"],
        email_source_label="Finanzas",
        email_query="in:inbox",
    )

    class _ConfigConnectionService(_FakeConnectionService):
        def __init__(self, connection: IngestionConnectionDTO | None) -> None:
            super().__init__()
            self._connection = connection

        def get_connection_by_natural_key(self, **_kwargs: object) -> IngestionConnectionDTO | None:
            return self._connection

    source = _FakeSource([])
    conn_svc = _ConfigConnectionService(db_conn)
    run_svc = _FakeRunService()
    flow_fn = email_flow_mod.build_email_ingestion_flow(
        deps=EmailFlowDeps(
            flow_settings=EmailFlowSettings(owner_id=owner_id, dry_run=False),
            source=source,
            bridge=_FakeBridge(),
            owner=owner,
            establish_db=False,
            verify_owner=False,
            connection_service=conn_svc,
            run_service=run_svc,
        )
    )
    flow_fn(None)
    assert source.last_filter is not None
    assert source.last_filter.extra == {
        "senders": ["chase.com", "global66.com"],
        "subjects": ["Transaction Alert"],
        "source_label": "Finanzas",
        "q": "in:inbox",
    }
    assert conn_svc.upserts[0]["kwargs"].get("preserve_existing_config") is True

    disabled_source = _FakeSource([_raw("should-not-fetch")])
    disabled_flow = email_flow_mod.build_email_ingestion_flow(
        deps=EmailFlowDeps(
            flow_settings=EmailFlowSettings(owner_id=owner_id, dry_run=False),
            source=disabled_source,
            bridge=_FakeBridge(),
            owner=owner,
            establish_db=False,
            verify_owner=False,
            connection_service=_ConfigConnectionService(db_conn.model_copy(update={"enabled": False})),
            run_service=_FakeRunService(),
        )
    )
    disabled_result = disabled_flow(None)
    assert disabled_result.fetched == 0
    assert disabled_source.last_filter is None


def test_flow_fails_closed_when_no_channel_filters_configured() -> None:
    from papita_ingestor_email.flows import email_flow as email_flow_mod

    owner_id = uuid.uuid4()
    source = _FakeSource([_raw("private-personal-email")])
    flow_fn = email_flow_mod.build_email_ingestion_flow(
        deps=EmailFlowDeps(
            flow_settings=EmailFlowSettings(owner_id=owner_id, dry_run=False),
            source=source,
            bridge=_FakeBridge(),
            owner=users_dto_for_owner_id(owner_id),
            establish_db=False,
            verify_owner=False,
            connection_service=_FakeConnectionService(),
            run_service=_FakeRunService(),
        )
    )
    result = flow_fn(None)
    assert result.fetched == 0
    assert source.last_filter is None


def test_email_dead_letter_redacts_raw_email_body() -> None:
    import json

    bridge = _FakeBridge()
    secret_body = b"From: private@personal.com\r\nSubject: 2FA\r\n\r\nYour OTP is 998877"
    source = _FakeSource(
        [
            RawRecord(
                source_id="fake-gmail",
                source_ref="msg-secret-1",
                content=secret_body,
                metadata={"sender": "Private User <private@personal.com>"},
                ingestion_source=IngestionSource.EMAIL,
            )
        ]
    )
    owner_id = uuid.uuid4()
    runner = build_email_runner(
        EmailFlowDeps(
            flow_settings=EmailFlowSettings(owner_id=owner_id),
            source=source,
            bridge=bridge,
            owner=users_dto_for_owner_id(owner_id),
            establish_db=False,
            verify_owner=False,
        )
    )
    result = runner.run()
    assert result.dead_lettered == 1
    assert len(bridge.dead_letters) == 1
    dlq_payload = bridge.dead_letters[0]["raw_payload"]
    assert "998877" not in dlq_payload
    assert "private@personal.com" not in dlq_payload
    parsed = json.loads(dlq_payload)
    assert parsed["redacted"] is True
    assert parsed["sender_domain"] == "personal.com"
    assert parsed["source_ref"] == "msg-secret-1"


def test_email_flow_settings_parses_env_channel_filters(monkeypatch: object) -> None:
    import pytest

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)
    mp.setenv("PAPITA_INGESTOR_OWNER_ID", str(uuid.uuid4()))
    mp.setenv("PAPITA_INGESTOR_EMAIL_SENDERS", "notificacionesbancolombia.com, nequi.com.co ")
    mp.setenv("PAPITA_INGESTOR_EMAIL_SUBJECTS", '["Alertas y Notificaciones", "Transferencia"]')
    mp.setenv("PAPITA_INGESTOR_EMAIL_SOURCE_LABEL", "  Bank Alerts  ")
    mp.setenv("PAPITA_INGESTOR_EMAIL_QUERY", "  ")

    settings = EmailFlowSettings()
    assert settings.email_senders == ["notificacionesbancolombia.com", "nequi.com.co"]
    assert settings.email_subjects == ["Alertas y Notificaciones", "Transferencia"]
    assert settings.email_source_label == "Bank Alerts"
    assert settings.email_query is None

    mp.setenv("PAPITA_INGESTOR_EMAIL_SENDERS", "")
    empty_sender_settings = EmailFlowSettings()
    assert empty_sender_settings.email_senders == []
    assert "senders" not in default_fetch_filter(empty_sender_settings).extra


def test_cli_once_applies_channel_filter_overrides(monkeypatch: object) -> None:
    import pytest

    from papita_ingestor_core.types.records import RunResult
    from papita_ingestor_email.flows import email_flow as email_flow_mod

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)
    mp.setenv("PAPITA_INGESTOR_OWNER_ID", str(uuid.uuid4()))
    captured: list[EmailFlowSettings] = []

    def _fake_build_flow(*, deps: EmailFlowDeps, **_kwargs: object) -> object:
        assert deps.flow_settings is not None
        captured.append(deps.flow_settings)
        return lambda _f: RunResult(fetched=0)

    with patch.object(email_flow_mod, "build_email_ingestion_flow", side_effect=_fake_build_flow):
        exit_code = email_flow_mod.main(
            [
                "--once",
                "--skip-env-file",
                "--skip-preflight",
                "--lookback-hours",
                "4",
                "--sender",
                "alertasynotificaciones@notificacionesbancolombia.com,nequi.com.co",
                "--subject",
                "Alertas y Notificaciones",
                "--source-label",
                "Finanzas",
                "--query",
                "in:inbox",
            ]
        )

    assert exit_code == 0
    assert len(captured) == 1
    assert captured[0].lookback_hours == 4
    assert captured[0].email_senders == [
        "alertasynotificaciones@notificacionesbancolombia.com",
        "nequi.com.co",
    ]
    assert captured[0].email_subjects == ["Alertas y Notificaciones"]
    assert captured[0].email_source_label == "Finanzas"
    assert captured[0].email_query == "in:inbox"


def test_flow_uses_per_user_gmail_token_and_parsing_rules(monkeypatch) -> None:
    """Hourly child run authenticates as the owner who enabled Gmail and applies their rules."""
    from papita_ingestor_email.flows import email_flow as email_flow_mod
    from papita_txnsmodel.access.ingestion.dto import IngestionConnectionDTO
    from papita_txnsmodel.security.gmail_token_crypto import build_gmail_token_fernet

    owner_id = uuid.uuid4()
    plaintext = "refresh-for-drestrepo"
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-value")
    monkeypatch.setenv("GMAIL_CLIENT_ID", "client-id")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "client-secret")
    monkeypatch.delenv("GMAIL_TOKEN_FILE", raising=False)
    ciphertext = build_gmail_token_fernet(jwt_secret_key="test-jwt-secret-value").encrypt(plaintext.encode()).decode()
    db_conn = IngestionConnectionDTO(
        id=uuid.uuid4(),
        owner_id=owner_id,
        provider="email",
        flow_name="papita-email-ingestion",
        enabled=True,
        gmail_access_enabled=True,
        gmail_connected_email="drestrepohinc@gmail.com",
        gmail_refresh_token_enc=ciphertext,
        lookback_hours=6,
        email_senders=["alerts@bank.com"],
        parsing_rules=[
            {
                "name": "drestrepo bank alerts",
                "enabled": True,
                "parser_mode": "auto",
                "sender_match": "alerts@bank.com",
            }
        ],
    )

    class _ConnectionService:
        def get_connection_by_natural_key(self, **_kwargs: object) -> IngestionConnectionDTO:
            return db_conn

        def upsert_connection(self, *, owner: UsersDTO, request: object, **kwargs: object) -> object:
            return SimpleNamespace(id=db_conn.id)

    captured: dict[str, object] = {}

    def _gmail_ctor(settings=None, **kwargs: object):
        captured["settings"] = settings
        captured["on_credentials_refreshed"] = kwargs.get("on_credentials_refreshed")
        return _FakeSource([])

    log_lines: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            log_lines.append(record.getMessage())

    logging.disable(logging.NOTSET)
    credential_logger = logging.getLogger("papita_ingestor_email.gmail_credentials")
    handler = _Capture()
    credential_logger.addHandler(handler)
    credential_logger.setLevel(logging.INFO)
    credential_logger.disabled = False
    try:
        with (
            patch("papita_ingestor_email.flows.email_flow.GmailSource", side_effect=_gmail_ctor),
            patch("papita_ingestor_email.flows.email_flow._attach_fk_enricher") as attach,
        ):
            flow_fn = email_flow_mod.build_email_ingestion_flow(
                deps=EmailFlowDeps(
                    flow_settings=EmailFlowSettings(owner_id=owner_id, dry_run=True),
                    bridge=_FakeBridge(),
                    owner=users_dto_for_owner_id(owner_id),
                    establish_db=False,
                    verify_owner=False,
                    persist_status=True,
                    connection_service=_ConnectionService(),
                    run_service=_FakeRunService(),
                )
            )
            result = flow_fn(None)
    finally:
        credential_logger.removeHandler(handler)

    logged = "\n".join(log_lines)
    settings = captured["settings"]
    assert settings is not None
    assert settings.refresh_token == plaintext
    assert callable(captured["on_credentials_refreshed"])
    assert settings.token_file is None
    assert result.fetched == 0
    attach.assert_called_once()
    assert attach.call_args.kwargs["db_conn"].gmail_connected_email == "drestrepohinc@gmail.com"
    assert attach.call_args.kwargs["db_conn"].parsing_rules[0]["name"] == "drestrepo bank alerts"
    # Logs identify the tenant by owner id only; mailbox addresses and tokens stay out.
    assert "drestrepohinc@gmail.com" not in logged
    assert plaintext not in logged
