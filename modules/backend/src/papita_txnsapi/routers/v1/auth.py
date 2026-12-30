"""Authentication routes — register, login, Google OAuth PKCE, refresh, and logout.

Maps HTTP under ``/api/v1/auth`` to self-hosted HS256 JWT helpers and optional
direct Google OAuth. Business logic stays in ``papita_txnsmodel`` /
``core.security``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm

from papita_ingestor_email.parsers.security import redact_sensitive_text
from papita_txnsapi.config.settings import Settings, get_settings
from papita_txnsapi.core.oauth_txns import consume_oauth_txn, store_oauth_txn
from papita_txnsapi.core.redis import get_redis_from_app
from papita_txnsapi.core.security import AuthSecurityManager, IssuedAccessToken
from papita_txnsapi.core.session_revocation import is_session_revoked, revoke_session
from papita_txnsapi.dependencies.auth import AUTH_ACCESS_COOKIE, AUTH_COOKIE_PATH, get_auth_manager, get_current_owner
from papita_txnsapi.dependencies.rate_limit import (
    enforce_auth_login_rate_limit,
    enforce_auth_oauth_rate_limit,
    enforce_auth_register_rate_limit,
    enforce_tenant_api_rate_limit,
)
from papita_txnsapi.dependencies.services import get_users_service
from papita_txnsapi.schemas.auth import (
    OAuthCodeExchangeRequest,
    OAuthStartResponse,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    SsoSessionRequest,
    TokenResponse,
    UserResponse,
)
from papita_txnsmodel.access.users.dto import UsersDTO
from papita_txnsmodel.model.enums import ProviderType
from papita_txnsmodel.services.users import UsersService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])

_UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}
_OAUTH_VERIFIER_COOKIE = "papita_oauth_cv"
_OAUTH_COOKIE_MAX_AGE = 600
_OAUTH_COOKIE_PATH = "/api/v1/auth"
_GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


def _api_oauth_callback_url(request: Request) -> str:
    """Absolute URL for the named ``GET /auth/oauth/callback`` route.

    Args:
        request: Incoming request used to reverse-lookup the callback path.

    Returns:
        Absolute callback URI (scheme/host from the request).
    """
    return str(request.url_for("oauth_callback_get"))


def _clear_oauth_pkce_cookies(response: Response) -> None:
    """Delete the PKCE flow-handle cookie after a browser OAuth callback.

    Args:
        response: Mutable response that clears the OAuth cookie names.

    Returns:
        None.
    """
    response.delete_cookie(key=_OAUTH_VERIFIER_COOKIE, path=_OAUTH_COOKIE_PATH)


def _has_direct_google_oauth(settings: Settings) -> bool:
    """Return True when local mode is configured with direct Google OAuth credentials."""
    return (
        settings.AUTH_PROVIDER == "local"
        and bool((settings.GOOGLE_OAUTH_CLIENT_ID or "").strip())
        and bool((settings.GOOGLE_OAUTH_CLIENT_SECRET or "").strip())
    )


_SAFE_RETURN_PATHS = {
    "/": "/",
    "/dashboard": "/dashboard",
    "/accounts": "/accounts",
    "/transactions": "/transactions",
    "/categories": "/categories",
    "/reports": "/reports",
    "/projections": "/projections",
    "/payment-dues": "/payment-dues",
    "/integrations": "/integrations",
    "/settings": "/settings",
    "/login": "/login",
    "/register": "/register",
}


def _sanitize_return_to(raw: str | None) -> str:
    """Allow only strict allowlisted relative SPA paths for post-OAuth redirects."""
    if not raw:
        return "/dashboard"
    candidate = raw.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate) or "\\" in candidate:
        return "/dashboard"
    if not candidate.startswith("/") or candidate.startswith("//"):
        return "/dashboard"
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme or parsed.netloc:
        return "/dashboard"
    base_path = _SAFE_RETURN_PATHS.get(parsed.path)
    if base_path is None:
        if parsed.path.startswith("/accounts/") and parsed.path.count("/") == 2:
            acc_id = parsed.path.removeprefix("/accounts/")
            if not acc_id or not all(ch.isalnum() or ch in "-_" for ch in acc_id):
                return "/dashboard"
            base_path = f"/accounts/{acc_id}"
        else:
            return "/dashboard"
    if parsed.query:
        safe_q = urllib.parse.urlencode(urllib.parse.parse_qsl(parsed.query, keep_blank_values=False))
        return f"{base_path}?{safe_q}" if safe_q else base_path
    return base_path


def _build_google_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_verifier: str,
) -> str:
    """Build Google OAuth2 authorization URL with PKCE S256."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    return f"{_GOOGLE_AUTH_URL}?{params}"


def _exchange_google_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Exchange Google authorization code for tokens and fetch verified OIDC userinfo."""
    token_body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    token_req = urllib.request.Request(
        _GOOGLE_TOKEN_URL,
        data=token_body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(token_req, timeout=15) as resp:  # nosec B310 - fixed HTTPS Google token URL
        token_payload = json.loads(resp.read().decode("utf-8"))
    access_token = str(token_payload.get("access_token") or "").strip()
    if not access_token:
        raise ValueError("Google token response missing access_token")

    userinfo_req = urllib.request.Request(
        _GOOGLE_USERINFO_URL,
        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(userinfo_req, timeout=15) as resp:  # nosec B310 - fixed HTTPS Google OIDC URL
        userinfo = json.loads(resp.read().decode("utf-8"))
    if not isinstance(userinfo, dict):
        raise ValueError("Invalid Google userinfo payload")
    return userinfo


def _access_token_from_request(request: Request) -> str | None:
    """Return the access JWT from the bearer header or the session cookie."""
    header = (request.headers.get("authorization") or "").strip()
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if token:
            return token
    cookie = (request.cookies.get(AUTH_ACCESS_COOKIE) or "").strip()
    return cookie or None


def _apply_access_session(
    response: Response,
    *,
    issued: IssuedAccessToken,
    settings: Settings,
) -> TokenResponse:
    """Set the session cookie to the absolute cap and return the access payload."""
    _set_access_token_cookie(
        response,
        access_token=issued.access_token,
        max_age=issued.cookie_max_age,
        secure=settings.oauth_cookie_secure(),
    )
    return TokenResponse(
        access_token=issued.access_token,
        token_type=settings.JWT_TOKEN_TYPE,
        expires_in=issued.expires_in,
        refresh_token=None,
    )


def _set_access_token_cookie(
    response: Response,
    *,
    access_token: str,
    max_age: int,
    secure: bool,
) -> None:
    """Persist the stateless JWT in an HttpOnly, SameSite=Lax cookie for browser reloads."""
    response.set_cookie(
        key=AUTH_ACCESS_COOKIE,
        value=access_token,
        max_age=max(int(max_age), 1),
        httponly=True,
        samesite="lax",
        secure=secure,
        path=AUTH_COOKIE_PATH,
    )


def _clear_access_token_cookie(response: Response) -> None:
    """Clear the browser HttpOnly access-token cookie on logout."""
    response.delete_cookie(key=AUTH_ACCESS_COOKIE, path=AUTH_COOKIE_PATH)


def _parse_oauth_provider(raw: str) -> ProviderType:
    """Parse a path/cookie provider string into an OAuth ``ProviderType``.

    Args:
        raw: Provider id such as ``google`` or ``github`` (case-insensitive).

    Returns:
        ``ProviderType`` that reports ``is_oauth()`` as true.

    Raises:
        HTTPException: 404 when the value is unknown or not an OAuth channel.
    """
    try:
        oauth_provider = ProviderType(raw.strip().lower())
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unsupported OAuth provider") from exc
    if not oauth_provider.is_oauth():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unsupported OAuth provider")
    return oauth_provider


class GoogleAccountLinkRefusedError(ValueError):
    """Google sign-in matched an account that also has a password and was not auto-linked."""


def _require_password_auth(settings: Settings) -> None:
    """Reject password signup/login unless ``PASSWORD_AUTH_ENABLED`` is set.

    Password signup does not prove email ownership, so an open endpoint lets anyone claim an
    address before its owner signs in with Google.

    Args:
        settings: Active API settings.

    Raises:
        HTTPException: 403 when password authentication is disabled.
    """
    if not settings.PASSWORD_AUTH_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password sign-in is disabled; use Google sign-in",
        )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=RegisterResponse)
def register_user(
    body: RegisterRequest,
    _rate_limit: Annotated[None, Depends(enforce_auth_register_rate_limit)],
    settings: Annotated[Settings, Depends(get_settings)],
    users_service: Annotated[UsersService, Depends(get_users_service)],
) -> RegisterResponse:
    """Register a new self-hosted user via ``UsersService``."""
    _require_password_auth(settings)
    resolved_username = body.username or UsersService.username_from_email(body.email)
    user = users_service.register(
        email=body.email,
        password=body.password,
        username=resolved_username,
        display_name=body.display_name,
        phone=body.phone,
        provider_type=body.provider_type,
    )
    return RegisterResponse.from_dto(user, email_confirmation_required=False)


@router.post("/login", response_model=TokenResponse)
def login(
    response: Response,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    _rate_limit: Annotated[None, Depends(enforce_auth_login_rate_limit)],
    settings: Annotated[Settings, Depends(get_settings)],
    users_service: Annotated[UsersService, Depends(get_users_service)],
    auth_manager: Annotated[AuthSecurityManager, Depends(get_auth_manager)],
) -> TokenResponse:
    """OAuth2 password flow — local credential verify and HS256 JWT issuance."""
    _require_password_auth(settings)
    user = users_service.verify_credentials(form.username, form.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers=_UNAUTHORIZED_HEADERS,
        )

    return _apply_access_session(
        response,
        issued=auth_manager.issue_access_token(str(user.id)),
        settings=settings,
    )


@router.post("/oauth/callback", response_model=TokenResponse)
def oauth_callback_post(
    body: OAuthCodeExchangeRequest,
    _rate_limit: Annotated[None, Depends(enforce_auth_oauth_rate_limit)],
) -> TokenResponse:
    """Browser PKCE flow completes via ``GET /auth/oauth/callback``."""
    _ = body
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Use GET /api/v1/auth/oauth/google?follow=true for direct Google OAuth PKCE",
    )


def _origin_from_url(url: str | None) -> str | None:
    """Return ``scheme://netloc`` from an absolute URL, or ``None``."""
    if not url:
        return None
    parsed = urllib.parse.urlsplit(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def _spa_origin(
    settings: Settings,
    request: Request,
    *,
    preferred_callback: str | None = None,
) -> str | None:
    """Return an allowlisted browser SPA origin for OAuth redirects.

    Preference order:
    1. Origin of the OAuth callback URI used for this flow (``preferred_callback`` /
       ``GOOGLE_OAUTH_REDIRECT_URI``) — Google's return has no SPA Referer, so this
       is what keeps Vite (:5173) from falling back to nginx (:3000).
    2. Request ``Origin`` / ``Referer`` when allowlisted.
    3. First ``ALLOWED_ORIGINS`` entry that is not the API itself (``:8000``).
    """
    allowed = {str(origin).strip().rstrip("/") for origin in settings.ALLOWED_ORIGINS if str(origin).strip()}
    candidates: list[str] = []
    for raw in (preferred_callback, (settings.GOOGLE_OAUTH_REDIRECT_URI or "").strip()):
        origin = _origin_from_url(raw)
        if origin is not None:
            candidates.append(origin)
    header_origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if header_origin:
        candidates.append(header_origin)
    referer = (request.headers.get("referer") or "").strip()
    referer_origin = _origin_from_url(referer)
    if referer_origin is not None:
        candidates.append(referer_origin)
    for candidate in candidates:
        if candidate in allowed:
            return candidate
    for origin in settings.ALLOWED_ORIGINS:
        value = str(origin).strip().rstrip("/")
        if value and not value.endswith(":8000"):
            return value
    return next(iter(allowed), None)


def _oauth_callback_uri(settings: Settings, request: Request) -> str:
    """Resolve the Google OAuth redirect URI, preferring the SPA origin over the API host.

    Vite's proxy uses ``changeOrigin``, so ``request.url_for`` alone would bind the
    callback to ``:8000``. That sets the session cookie on the API host and then
    relative ``/dashboard`` redirects land on a blank FastAPI 404.
    """
    configured = (settings.GOOGLE_OAUTH_REDIRECT_URI or "").strip()
    if configured:
        return configured
    spa = _spa_origin(settings, request)
    if spa is not None:
        return f"{spa}/api/v1/auth/oauth/callback"
    return _api_oauth_callback_url(request)


def _browser_redirect_url(
    settings: Settings,
    request: Request,
    path: str,
    *,
    preferred_callback: str | None = None,
) -> str:
    """Build a same-SPA redirect target (absolute when the callback hit the API host)."""
    safe = path if path.startswith("/login") else _sanitize_return_to(path)
    request_origin = f"{request.url.scheme}://{request.url.netloc}".rstrip("/")
    allowed = {str(origin).strip().rstrip("/") for origin in settings.ALLOWED_ORIGINS if str(origin).strip()}
    spa = _spa_origin(settings, request, preferred_callback=preferred_callback)
    # Vite ``changeOrigin`` makes FastAPI see ``:8000`` even when the browser is on
    # ``:5173``. Prefer the SPA origin from the OAuth callback URI in that case.
    if request_origin in allowed and (spa is None or request_origin == spa):
        return safe
    if spa is not None:
        return f"{spa}{safe}"
    return safe


def _redirect_oauth_failed(
    settings: Settings,
    request: Request,
    *,
    preferred_callback: str | None = None,
    reason: str = "1",
) -> RedirectResponse:
    """Redirect the browser to the SPA login page with an OAuth error flag (``1`` is generic)."""
    failed = RedirectResponse(
        url=_browser_redirect_url(
            settings,
            request,
            f"/login?oauth_error={reason}",
            preferred_callback=preferred_callback,
        ),
        status_code=status.HTTP_302_FOUND,
    )
    _clear_oauth_pkce_cookies(failed)
    return failed


def _google_not_configured() -> HTTPException:
    """Return the 503 raised when Google OAuth credentials are not configured."""
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Google OAuth is not configured (set GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET)",
    )


def _provision_google_user(
    users_service: UsersService,
    userinfo: dict[str, Any],
    *,
    password_auth_enabled: bool,
) -> UsersDTO:
    """Resolve or create the tenant user for a verified Google OIDC profile.

    Args:
        users_service: Tenant user service.
        userinfo: Google OIDC userinfo payload.
        password_auth_enabled: Whether password signup is open; when it is, a row with a password
            may have been created by someone who does not own the address.

    Returns:
        Active tenant user matching the Google account email.

    Raises:
        GoogleAccountLinkRefusedError: When password auth is on and the matching row has a password.
        ValueError: When the email is missing/unverified or the user is inactive or deleted.
    """
    email = str(userinfo.get("email") or "").strip().lower()
    if not email or not userinfo.get("email_verified", False):
        raise ValueError("Google account email is missing or unverified")
    user = users_service.get_by_email(email)
    if user is None:
        subject = str(userinfo.get("sub") or email).strip()
        return users_service.ensure_from_auth_subject(
            subject=uuid.uuid5(uuid.NAMESPACE_URL, f"google:{subject}"),
            email=email,
            display_name=str(userinfo.get("name") or "").strip() or None,
            provider_type=ProviderType.GOOGLE,
        )
    if not user.active or user.deleted_at is not None:
        raise ValueError("User is inactive or deleted")
    if password_auth_enabled and user.password is not None:
        raise GoogleAccountLinkRefusedError("Existing password account was not linked to Google sign-in")
    return user


@router.get("/oauth/callback", response_model=TokenResponse, name="oauth_callback_get")
def oauth_callback_get(
    request: Request,
    _rate_limit: Annotated[None, Depends(enforce_auth_oauth_rate_limit)],
    settings: Annotated[Settings, Depends(get_settings)],
    users_service: Annotated[UsersService, Depends(get_users_service)],
    auth_manager: Annotated[AuthSecurityManager, Depends(get_auth_manager)],
    *,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> TokenResponse | JSONResponse | RedirectResponse:
    """Browser redirect target for direct Google OAuth PKCE.

    On success sets the HttpOnly access-token cookie and redirects to the
    allowlisted SPA path; failures redirect to ``/login?oauth_error=1`` (or
    ``account_exists`` when an existing password account is not linked).
    """
    if not _has_direct_google_oauth(settings):
        raise _google_not_configured()

    txn = (
        consume_oauth_txn(
            request.cookies.get(_OAUTH_VERIFIER_COOKIE),
            redis_client=get_redis_from_app(request.app),
        )
        or {}
    )
    code_verifier = txn.get("code_verifier")
    state_ok = bool(state and txn.get("state") and secrets.compare_digest(state, str(txn["state"])))
    redirect_uri = txn.get("redirect_to") or _oauth_callback_uri(settings, request)
    if error or not code or not code_verifier or not state_ok:
        logger.warning("Direct Google OAuth callback rejected (error=%s, state_ok=%s)", bool(error), state_ok)
        return _redirect_oauth_failed(settings, request, preferred_callback=redirect_uri)

    try:
        userinfo = _exchange_google_code(
            client_id=(settings.GOOGLE_OAUTH_CLIENT_ID or "").strip(),
            client_secret=(settings.GOOGLE_OAUTH_CLIENT_SECRET or "").strip(),
            code=code,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
        )
        user = _provision_google_user(
            users_service,
            userinfo,
            password_auth_enabled=settings.PASSWORD_AUTH_ENABLED,
        )
    except GoogleAccountLinkRefusedError:
        logger.warning("Direct Google OAuth refused to link an existing password account")
        return _redirect_oauth_failed(settings, request, preferred_callback=redirect_uri, reason="account_exists")
    except Exception as exc:  # noqa: BLE001 - browser flow must never 500; map any IdP/DB failure to login
        logger.warning("Direct Google OAuth exchange failed: %s", redact_sensitive_text(str(exc)))
        return _redirect_oauth_failed(settings, request, preferred_callback=redirect_uri)

    redirect_resp = RedirectResponse(
        url=_browser_redirect_url(
            settings,
            request,
            txn.get("next_path") or "/dashboard",
            preferred_callback=redirect_uri,
        ),
        status_code=status.HTTP_302_FOUND,
    )
    _apply_access_session(
        redirect_resp,
        issued=auth_manager.issue_access_token(str(user.id)),
        settings=settings,
    )
    _clear_oauth_pkce_cookies(redirect_resp)
    return redirect_resp


@router.get("/oauth/{provider}", response_model=OAuthStartResponse)
def start_oauth(
    provider: str,
    request: Request,
    _rate_limit: Annotated[None, Depends(enforce_auth_oauth_rate_limit)],
    settings: Annotated[Settings, Depends(get_settings)],
    follow: bool = False,
    return_to: str = "/dashboard",
) -> OAuthStartResponse | RedirectResponse:
    """Start direct Google OAuth (PKCE).

    With ``follow=true`` the browser is redirected to Google and the PKCE flow
    handle is stored in a short-lived HttpOnly cookie; otherwise the authorize
    URL is returned as JSON.
    """
    oauth_provider = _parse_oauth_provider(provider)
    if oauth_provider != ProviderType.GOOGLE or not _has_direct_google_oauth(settings):
        raise _google_not_configured()

    callback_uri = _oauth_callback_uri(settings, request)
    code_verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(24)
    auth_url = _build_google_authorize_url(
        client_id=(settings.GOOGLE_OAUTH_CLIENT_ID or "").strip(),
        redirect_uri=callback_uri,
        state=state,
        code_verifier=code_verifier,
    )
    if not follow:
        return OAuthStartResponse(provider=oauth_provider, url=auth_url, code_verifier=code_verifier)

    flow_handle = str(uuid.uuid4())
    store_oauth_txn(
        flow_handle,
        {
            "code_verifier": code_verifier,
            "provider": oauth_provider.value,
            "redirect_to": callback_uri,
            "state": state,
            "next_path": _sanitize_return_to(return_to),
        },
        ttl_seconds=_OAUTH_COOKIE_MAX_AGE,
        redis_client=get_redis_from_app(request.app),
    )
    response = RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key=_OAUTH_VERIFIER_COOKIE,
        value=flow_handle,
        max_age=_OAUTH_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=settings.oauth_cookie_secure(),
        path=_OAUTH_COOKIE_PATH,
    )
    return response


@router.post("/sso", response_model=TokenResponse)
def complete_sso(
    body: SsoSessionRequest,
    _rate_limit: Annotated[None, Depends(enforce_auth_oauth_rate_limit)],
) -> TokenResponse:
    """Deprecated external SSO endpoint (use direct Google OAuth PKCE)."""
    _ = body
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Use GET /api/v1/auth/oauth/google?follow=true for direct Google OAuth PKCE",
    )


@router.get("/me", response_model=UserResponse)
def get_current_user(
    owner: Annotated[UsersDTO, Depends(get_current_owner)],
    _rate_limit: Annotated[None, Depends(enforce_tenant_api_rate_limit)],
) -> UserResponse:
    """Return the authenticated user profile (protected route smoke test).

    Uses ``get_current_owner``, which verifies the bearer JWT (header or
    HttpOnly cookie). Tenant API rate limits apply (same Free/Pro/Enterprise
    quotas as other protected routers).

    Args:
        owner: Authenticated tenant user resolved from the bearer JWT.
        _rate_limit: Tenant API rate-limit dependency (side effect only).

    Returns:
        Public ``UserResponse`` for the current session user (never includes password).

    Raises:
        HTTPException: 401 when credentials are missing/invalid; 429 when the
            tenant API quota is exceeded.
    """
    return UserResponse.from_dto(owner)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    request: Request,
    response: Response,
    _rate_limit: Annotated[None, Depends(enforce_auth_oauth_rate_limit)],
    settings: Annotated[Settings, Depends(get_settings)],
    auth_manager: Annotated[AuthSecurityManager, Depends(get_auth_manager)],
    body: RefreshRequest | None = None,
) -> TokenResponse:
    """Reissue the access JWT while the absolute session cap is still in the future.

    The current access token is read from the ``Authorization`` bearer header or
    the HttpOnly session cookie. ``body.refresh_token`` is accepted for older
    clients and is not a second credential. An elapsed access ``exp`` still
    renews until ``session_exp``.
    """
    _ = body
    current = _access_token_from_request(request)
    if not current:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers=_UNAUTHORIZED_HEADERS,
        )
    redis_client = get_redis_from_app(request.app)
    issued = auth_manager.renew_access_token(
        current,
        is_revoked=lambda session_id: is_session_revoked(redis_client, session_id),
    )
    if issued is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers=_UNAUTHORIZED_HEADERS,
        )
    logger.info("Renewed access session")
    return _apply_access_session(response, issued=issued, settings=settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def logout(
    request: Request,
    _rate_limit: Annotated[None, Depends(enforce_auth_oauth_rate_limit)],
    auth_manager: Annotated[AuthSecurityManager, Depends(get_auth_manager)],
) -> Response:
    """Revoke the current session server-side and clear the access-token cookie.

    The session id stays revoked until its absolute cap, so a copied token can no longer
    call the API or be renewed. Always answers 204 so logout is idempotent.
    """
    current = _access_token_from_request(request)
    claims = auth_manager.session_claims(current) if current else None
    if claims is not None:
        session_id, session_exp = claims
        revoke_session(get_redis_from_app(request.app), session_id, session_exp)
        logger.info("Revoked access session on logout")
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_access_token_cookie(response)
    return response
