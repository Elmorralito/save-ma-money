"""Unit tests for session revocation and token renewal edge cases (Codecov patch gaps)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import jwt
import pytest
from redis.exceptions import RedisError

from papita_txnsapi.config.settings import get_settings
from papita_txnsapi.core import session_revocation
from papita_txnsapi.core.security import (
    _SESSION_EXP_CLAIM,
    AuthSecurityManager,
    _as_utc,
    _claim_datetime,
)
from papita_txnsapi.core.session_revocation import (
    clear_local_revocations,
    is_session_revoked,
    revoke_session,
)


def _future(seconds: int = 3600) -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


def _encode(claims: dict) -> str:
    """Sign arbitrary claims with the configured secret, for crafting edge-case tokens."""
    settings = get_settings()
    payload = {"type": settings.JWT_TOKEN_TYPE, **claims}
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


class TestSessionRevocationRedis:
    """Redis-backed paths of revoke_session and is_session_revoked."""

    def test_revoke_writes_namespaced_key_with_ttl(self) -> None:
        client = MagicMock()
        revoke_session(client, "sid-redis-write", _future(600))
        client.set.assert_called_once()
        args, kwargs = client.set.call_args
        assert "sid-redis-write" in args[0]
        assert args[1] == "1"
        assert 0 < kwargs["ex"] <= 600

    def test_revoke_redis_error_is_logged_not_raised(self, caplog: pytest.LogCaptureFixture) -> None:
        client = MagicMock()
        client.set.side_effect = RedisError("down")
        with caplog.at_level("WARNING"):
            revoke_session(client, "sid-redis-down", _future(600))
        assert "not persisted to Redis" in caplog.text
        # The in-process record is still written, so this process honors the logout.
        assert is_session_revoked(None, "sid-redis-down") is True

    def test_revoke_with_expired_cap_writes_nothing(self) -> None:
        client = MagicMock()
        revoke_session(client, "sid-expired", datetime.now(timezone.utc) - timedelta(seconds=5))
        client.set.assert_not_called()
        assert is_session_revoked(None, "sid-expired") is False

    def test_is_revoked_consults_redis_when_not_local(self) -> None:
        client = MagicMock()
        client.exists.return_value = 1
        assert is_session_revoked(client, "sid-only-in-redis") is True
        client.exists.assert_called_once()

    def test_is_revoked_false_when_redis_has_no_key(self) -> None:
        client = MagicMock()
        client.exists.return_value = 0
        assert is_session_revoked(client, "sid-unknown") is False

    def test_is_revoked_redis_error_falls_back_to_false(self, caplog: pytest.LogCaptureFixture) -> None:
        client = MagicMock()
        client.exists.side_effect = RedisError("down")
        with caplog.at_level("WARNING"):
            assert is_session_revoked(client, "sid-check-down") is False
        assert "in-process state only" in caplog.text


class TestOAuthTxnRedisStore:
    """Redis GETDEL backing for single-use OAuth PKCE transactions."""

    def test_store_and_consume_use_redis_set_and_getdel(self) -> None:
        from papita_txnsapi.core.oauth_txns import consume_oauth_txn, store_oauth_txn

        client = MagicMock()
        client.getdel.return_value = b'{"state": "s1", "code_verifier": "cv1"}'
        store_oauth_txn("txn-1", {"state": "s1", "code_verifier": "cv1"}, ttl_seconds=600, redis_client=client)
        client.set.assert_called_once()
        result = consume_oauth_txn("txn-1", redis_client=client)
        assert result == {"state": "s1", "code_verifier": "cv1"}
        client.getdel.assert_called_once()

    def test_store_and_consume_fall_back_to_memory_on_redis_error(self) -> None:
        from papita_txnsapi.core.oauth_txns import consume_oauth_txn, store_oauth_txn

        client = MagicMock()
        client.set.side_effect = RedisError("down")
        client.getdel.side_effect = RedisError("down")
        store_oauth_txn("txn-2", {"state": "s2"}, ttl_seconds=600, redis_client=client)
        assert consume_oauth_txn("txn-2", redis_client=client) == {"state": "s2"}
        assert consume_oauth_txn("txn-2", redis_client=client) is None


class TestSessionRevocationLocalState:
    """In-process revocation map: pruning and the size cap."""

    def test_expired_local_entries_are_pruned_on_next_revoke(self) -> None:
        clear_local_revocations()
        session_revocation._local_revoked["sid-stale"] = time.time() - 1  # noqa: SLF001
        revoke_session(None, "sid-fresh", _future(600))
        assert "sid-stale" not in session_revocation._local_revoked  # noqa: SLF001
        assert "sid-fresh" in session_revocation._local_revoked  # noqa: SLF001

    def test_local_map_stops_growing_at_cap(self, monkeypatch: pytest.MonkeyPatch) -> None:
        clear_local_revocations()
        monkeypatch.setattr(session_revocation, "_MAX_LOCAL_ENTRIES", 1)
        revoke_session(None, "sid-first", _future(600))
        revoke_session(None, "sid-second", _future(600))
        assert "sid-first" in session_revocation._local_revoked  # noqa: SLF001
        assert "sid-second" not in session_revocation._local_revoked  # noqa: SLF001
        clear_local_revocations()


class TestClaimParsing:
    """Helpers that normalize JWT datetime claims."""

    def test_naive_datetime_is_treated_as_utc(self) -> None:
        naive = datetime(2030, 1, 1, 12, 0, 0)
        result = _as_utc(naive)
        assert result.tzinfo == timezone.utc
        assert result.hour == 12

    def test_aware_datetime_is_converted_to_utc(self) -> None:
        offset = timezone(timedelta(hours=-5))
        result = _as_utc(datetime(2030, 1, 1, 7, 0, 0, tzinfo=offset))
        assert result.tzinfo == timezone.utc
        assert result.hour == 12

    @pytest.mark.parametrize("value", [True, False])
    def test_booleans_are_rejected(self, value: bool) -> None:
        assert _claim_datetime(value) is None

    def test_numeric_claim_is_parsed_as_unix_time(self) -> None:
        parsed = _claim_datetime(1_900_000_000)
        assert parsed is not None
        assert parsed.tzinfo == timezone.utc
        assert int(parsed.timestamp()) == 1_900_000_000

    def test_datetime_claim_is_returned_in_utc(self) -> None:
        parsed = _claim_datetime(datetime(2030, 6, 1, tzinfo=timezone.utc))
        assert parsed is not None
        assert parsed.year == 2030

    def test_unsupported_claim_type_is_rejected(self) -> None:
        assert _claim_datetime("2030-01-01") is None


class TestSessionClaimsValidation:
    """session_claims must reject tokens missing or mangling sid and session cap."""

    def test_missing_sid_is_rejected(self) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": "user-1", _SESSION_EXP_CLAIM: int(_future().timestamp())})
        assert manager.session_claims(token) is None

    def test_empty_sid_is_rejected(self) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": "user-1", "sid": "", _SESSION_EXP_CLAIM: int(_future().timestamp())})
        assert manager.session_claims(token) is None

    def test_missing_session_cap_is_rejected(self) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": "user-1", "sid": "abc"})
        assert manager.session_claims(token) is None

    def test_valid_claims_return_sid_and_cap(self) -> None:
        manager = AuthSecurityManager(get_settings())
        cap = int(_future().timestamp())
        token = _encode({"sub": "user-1", "sid": "sid-ok", _SESSION_EXP_CLAIM: cap})
        result = manager.session_claims(token)
        assert result is not None
        assert result[0] == "sid-ok"
        assert int(result[1].timestamp()) == cap


class TestRenewAccessTokenGuards:
    """renew_access_token must refuse tokens it cannot safely extend."""

    def test_wrong_token_type_is_not_renewed(self) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": "user-1", "sid": "s", _SESSION_EXP_CLAIM: int(_future().timestamp())})
        bad_type = _encode({"type": "not-the-access-type", "sub": "user-1", "sid": "s"})
        assert manager.renew_access_token(token) is not None
        assert manager.renew_access_token(bad_type) is None

    @pytest.mark.parametrize("sub", ["", "   ", None, 42])
    def test_blank_or_non_string_subject_is_not_renewed(self, sub: object) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": sub, "sid": "s", _SESSION_EXP_CLAIM: int(_future().timestamp())})
        assert manager.renew_access_token(token) is None

    def test_revoked_session_is_not_renewed(self) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": "user-1", "sid": "sid-revoked", _SESSION_EXP_CLAIM: int(_future().timestamp())})
        assert manager.renew_access_token(token, is_revoked=lambda sid: sid == "sid-revoked") is None

    def test_session_past_absolute_cap_is_not_renewed(self) -> None:
        manager = AuthSecurityManager(get_settings())
        past_cap = int((datetime.now(timezone.utc) - timedelta(seconds=30)).timestamp())
        token = _encode({"sub": "user-1", "sid": "sid-capped", _SESSION_EXP_CLAIM: past_cap})
        assert manager.renew_access_token(token) is None

    def test_legacy_token_without_cap_uses_iat_plus_session_age(self) -> None:
        settings = get_settings()
        manager = AuthSecurityManager(settings)
        issued_at = int(datetime.now(timezone.utc).timestamp())
        token = _encode({"sub": "user-legacy", "sid": "sid-legacy", "iat": issued_at})
        renewed = manager.renew_access_token(token)
        assert renewed is not None
        assert renewed.cookie_max_age <= settings.BFF_SESSION_MAX_AGE_SECONDS

    def test_token_without_cap_or_iat_is_not_renewed(self) -> None:
        manager = AuthSecurityManager(get_settings())
        token = _encode({"sub": "user-bare", "sid": "sid-bare"})
        assert manager.renew_access_token(token) is None

    def test_empty_token_is_rejected(self) -> None:
        manager = AuthSecurityManager(get_settings())
        assert manager.session_claims("") is None
        assert manager.renew_access_token("   ") is None
