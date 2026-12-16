import {
  apiFetch,
  clearAuthTokens,
  getAccessExpiresAt,
  getAccessToken,
  getRefreshToken,
  isPapitaApiError,
  renewAccessSession,
  setAuthTokens,
} from "@/api/http";

export type BffUser = {
  id: string;
  username: string;
  email: string;
  display_name: string | null;
  phone: string | null;
  provider?: string;
  provider_type?: string;
  auth_provider: string;
  created_at: string | null;
};

export type BffSession = {
  authenticated: boolean;
  user: BffUser | null;
  csrf_token: string | null;
  session_backend: string | null;
  access_expires_at: number | null;
};

type TokenPayload = {
  access_token: string;
  token_type?: string;
  expires_in?: number | null;
  refresh_token?: string | null;
};

function unauthenticatedSession(): BffSession {
  return {
    authenticated: false,
    user: null,
    csrf_token: null,
    session_backend: "bearer",
    access_expires_at: null,
  };
}

async function sessionFromMe(signal?: AbortSignal): Promise<BffSession> {
  const { data: user } = await apiFetch<BffUser>("/api/v1/auth/me", {
    signal,
    skipAuthRefresh: true,
  });
  return {
    authenticated: true,
    user: {
      ...user,
      provider: user.provider ?? user.provider_type ?? "email",
    },
    csrf_token: null,
    session_backend: getAccessToken() ? "bearer" : "cookie",
    access_expires_at: getAccessExpiresAt(),
  };
}

/** Resolve current session via Bearer token or HttpOnly cookie + ``GET /api/v1/auth/me``. */
export async function getBffSession(signal?: AbortSignal): Promise<BffSession> {
  try {
    return await sessionFromMe(signal);
  } catch (error) {
    if (isPapitaApiError(error) && error.status === 401) {
      const renewed = await renewAccessSession();
      if (renewed) {
        try {
          return await sessionFromMe(signal);
        } catch (retryError) {
          if (
            isPapitaApiError(retryError) &&
            (retryError.status === 401 || retryError.status === 403)
          ) {
            clearAuthTokens();
            return unauthenticatedSession();
          }
          throw retryError;
        }
      }
    }
    if (isPapitaApiError(error) && (error.status === 401 || error.status === 403)) {
      clearAuthTokens();
      return unauthenticatedSession();
    }
    throw error;
  }
}

/** ``POST /api/v1/auth/login`` (OAuth2 form) + ``GET /api/v1/auth/me``. */
export async function bffLogin(input: { email: string; password: string }): Promise<BffSession> {
  const form = new URLSearchParams({
    username: input.email.trim(),
    password: input.password,
  });
  const { data: token } = await apiFetch<TokenPayload>("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
    skipAuthRefresh: true,
  });
  setAuthTokens({
    accessToken: token.access_token,
    refreshToken: token.refresh_token ?? null,
    expiresIn: token.expires_in ?? 3600,
  });
  return getBffSession();
}

/** ``POST /api/v1/auth/register`` — creates user; does not open a session. */
export async function bffRegister(input: {
  email: string;
  password: string;
  display_name?: string;
}): Promise<BffUser & { email_confirmation_required: boolean }> {
  const { data } = await apiFetch<BffUser & { email_confirmation_required?: boolean }>(
    "/api/v1/auth/register",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      skipAuthRefresh: true,
    },
  );
  return {
    ...data,
    provider: data.provider ?? data.provider_type ?? "email",
    email_confirmation_required: Boolean(data.email_confirmation_required),
  };
}

/** ``POST /api/v1/auth/refresh`` — slide the access token inside the session cap. */
export async function bffRefresh(signal?: AbortSignal): Promise<BffSession> {
  void signal;
  const renewed = await renewAccessSession();
  if (!renewed) {
    clearAuthTokens();
    return unauthenticatedSession();
  }
  return getBffSession(signal);
}

/** ``POST /api/v1/auth/logout`` — clears in-memory tokens and HttpOnly session cookie. */
export async function bffLogout(): Promise<void> {
  const access = getAccessToken();
  const refresh = getRefreshToken();
  clearAuthTokens();
  try {
    await apiFetch<undefined>("/api/v1/auth/logout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...(access ? { access_token: access } : {}),
        refresh_token: refresh ?? "local-stateless",
      }),
      skipAuthRefresh: true,
    });
  } catch {
    // Best-effort: the API revokes the session and clears the cookie; local tokens are already gone.
  }
}

export type BffOAuthProvider = "google";

/** Same-origin OAuth start URL (`/api/v1/auth/oauth/{provider}?follow=true&return_to=...`). */
export function bffOAuthStartUrl(
  provider: BffOAuthProvider,
  returnTo: string = "/dashboard",
): string {
  const params = new URLSearchParams({ follow: "true", return_to: returnTo });
  return `/api/v1/auth/oauth/${provider}?${params.toString()}`;
}
