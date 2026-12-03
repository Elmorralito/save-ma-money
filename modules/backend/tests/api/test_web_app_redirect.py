"""Redirects from API-origin SPA paths (for example the Gmail OAuth callback landing) to the web app."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_settings_path_redirects_to_web_app_with_query(client: TestClient) -> None:
    """GET /settings on the API host forwards to the SPA and keeps the query string."""
    res = client.get(
        "/settings?tab=integrations&gmail=connected",
        follow_redirects=False,
    )

    assert res.status_code == 302
    assert res.headers["location"] == "http://localhost:5173/settings?tab=integrations&gmail=connected"


def test_settings_path_without_query_redirects_to_web_app(client: TestClient) -> None:
    """A bare /settings hit still forwards to the SPA without a trailing query marker."""
    res = client.get("/settings", follow_redirects=False)

    assert res.status_code == 302
    assert res.headers["location"] == "http://localhost:5173/settings"
