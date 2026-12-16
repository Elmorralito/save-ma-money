"""Unit tests for auth router URL, header, and redirect helpers (Codecov patch gaps, no database)."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from papita_txnsapi.config.settings import get_settings
from papita_txnsapi.dependencies.auth import AUTH_ACCESS_COOKIE
from papita_txnsapi.routers.v1 import auth as auth_router
from papita_txnsapi.routers.v1.auth import (
    _access_token_from_request,
    _browser_redirect_url,
    _oauth_callback_uri,
    _origin_from_url,
)


def _request(headers: dict[str, str] | None = None) -> Request:
    """Build a bare Starlette request with the API host (no server round-trip)."""
    raw_headers = {"host": "api.test", **(headers or {})}
    scope = {
        "type": "http",
        "method": "GET",
        "scheme": "http",
        "server": ("api.test", 80),
        "path": "/api/v1/auth/oauth/start",
        "query_string": b"",
        "root_path": "",
        "headers": [(key.lower().encode(), value.encode()) for key, value in raw_headers.items()],
    }
    return Request(scope)


class TestAccessTokenFromRequest:
    """The bearer header wins; the session cookie is the fallback."""

    def test_bearer_header_is_used(self) -> None:
        request = _request({"authorization": "Bearer header-token"})
        assert _access_token_from_request(request) == "header-token"

    def test_blank_bearer_falls_back_to_cookie(self) -> None:
        request = _request({"authorization": "Bearer    ", "cookie": f"{AUTH_ACCESS_COOKIE}=cookie-token"})
        assert _access_token_from_request(request) == "cookie-token"

    def test_non_bearer_scheme_falls_back_to_cookie(self) -> None:
        request = _request({"authorization": "Basic abc", "cookie": f"{AUTH_ACCESS_COOKIE}=cookie-token"})
        assert _access_token_from_request(request) == "cookie-token"

    def test_no_credentials_returns_none(self) -> None:
        assert _access_token_from_request(_request()) is None


class TestOriginFromUrl:
    """Only absolute URLs contribute an origin."""

    def test_empty_url_has_no_origin(self) -> None:
        assert _origin_from_url(None) is None
        assert _origin_from_url("   ") is None

    def test_relative_url_has_no_origin(self) -> None:
        assert _origin_from_url("/login") is None

    def test_absolute_url_keeps_scheme_and_host_only(self) -> None:
        assert _origin_from_url("https://app.example.com/some/path?x=1") == "https://app.example.com"


class TestOAuthCallbackUri:
    """The callback URI is configured, derived from the SPA origin, or from the API host."""

    def test_configured_redirect_uri_wins(self) -> None:
        settings = get_settings().model_copy(
            update={"GOOGLE_OAUTH_REDIRECT_URI": "https://app.example.com/api/v1/auth/oauth/callback"}
        )
        assert _oauth_callback_uri(settings, _request()) == "https://app.example.com/api/v1/auth/oauth/callback"

    def test_spa_origin_builds_callback_when_unconfigured(self) -> None:
        settings = get_settings().model_copy(
            update={"GOOGLE_OAUTH_REDIRECT_URI": "", "ALLOWED_ORIGINS": ["http://localhost:5173"]}
        )
        assert _oauth_callback_uri(settings, _request()) == "http://localhost:5173/api/v1/auth/oauth/callback"

    def test_falls_back_to_api_host_without_any_spa_origin(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # url_for needs a mounted app; stub the API-host URL builder instead.
        monkeypatch.setattr(auth_router, "_api_oauth_callback_url", lambda _request: "http://api.test/cb")
        settings = get_settings().model_copy(update={"GOOGLE_OAUTH_REDIRECT_URI": "", "ALLOWED_ORIGINS": []})
        assert _oauth_callback_uri(settings, _request()) == "http://api.test/cb"


class TestBrowserRedirectUrl:
    """Redirects stay on the SPA origin when the callback landed on the API host."""

    def test_same_origin_redirect_stays_relative_to_request(self) -> None:
        settings = get_settings().model_copy(
            update={"GOOGLE_OAUTH_REDIRECT_URI": "", "ALLOWED_ORIGINS": ["http://api.test"]}
        )
        assert _browser_redirect_url(settings, _request(), "/dashboard") == "/dashboard"

    def test_api_host_redirect_goes_to_spa_origin(self) -> None:
        settings = get_settings().model_copy(
            update={
                "GOOGLE_OAUTH_REDIRECT_URI": "http://localhost:5173/api/v1/auth/oauth/callback",
                "ALLOWED_ORIGINS": ["http://localhost:5173"],
            }
        )
        assert _browser_redirect_url(settings, _request(), "/dashboard") == "http://localhost:5173/dashboard"

    def test_no_spa_origin_keeps_sanitized_path(self) -> None:
        settings = get_settings().model_copy(update={"GOOGLE_OAUTH_REDIRECT_URI": "", "ALLOWED_ORIGINS": []})
        assert _browser_redirect_url(settings, _request(), "/dashboard") == "/dashboard"
