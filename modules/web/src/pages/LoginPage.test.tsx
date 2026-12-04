import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as authApi from "@/api/auth";
import { LoginPage } from "@/pages/LoginPage";
import { QueryTestProvider } from "@/test/queryWrapper";

vi.mock("@/api/auth", () => ({
  getBffSession: vi.fn(),
  bffLogin: vi.fn(),
  bffOAuthStartUrl: (provider: string, returnTo = "/dashboard") =>
    `/api/v1/auth/oauth/${provider}?follow=true&return_to=${encodeURIComponent(returnTo)}`,
}));

vi.mock("@/auth/passwordAuthUi", () => ({
  isPasswordAuthUiEnabled: vi.fn(() => false),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("LoginPage (Google-only OAuth)", () => {
  beforeEach(async () => {
    const { isPasswordAuthUiEnabled } = await import("@/auth/passwordAuthUi");
    vi.mocked(isPasswordAuthUiEnabled).mockReturnValue(false);
    vi.mocked(authApi.getBffSession).mockResolvedValue({
      authenticated: false,
      user: null,
      csrf_token: null,
      session_backend: "bearer",
      access_expires_at: null,
    });
  });

  it("offers Google OAuth without password form when password UI is off", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });

    render(
      <QueryTestProvider>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Continue with Google/i }));
    expect(assign).toHaveBeenCalledWith(
      "/api/v1/auth/oauth/google?follow=true&return_to=%2Fdashboard",
    );
    expect(screen.getByRole("button", { name: /Redirecting to Google/i })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Continue with GitHub/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    expect(screen.getByText(/Google account is required/i)).toBeInTheDocument();

    vi.unstubAllGlobals();
  });

  it("surfaces oauth_error query as an alert", async () => {
    render(
      <QueryTestProvider>
        <MemoryRouter initialEntries={["/login?oauth_error=1"]}>
          <LoginPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(/Google sign-in didn’t finish/i);
  });

  it("explains when Google sign-in refused to open an existing account", async () => {
    render(
      <QueryTestProvider>
        <MemoryRouter initialEntries={["/login?oauth_error=account_exists"]}>
          <LoginPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(/password account/i);
    expect(screen.getByRole("alert")).toHaveTextContent(/isn’t available on this server/i);
  });

  it("does not echo unknown oauth_error values into the page", async () => {
    render(
      <QueryTestProvider>
        <MemoryRouter initialEntries={["/login?oauth_error=%3Cscript%3Eboom"]}>
          <LoginPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/Google sign-in didn’t finish/i);
    expect(alert).not.toHaveTextContent(/boom/);
  });

  it("shows checking session while the session query is pending", () => {
    vi.mocked(authApi.getBffSession).mockImplementation(() => new Promise(() => undefined));

    render(
      <QueryTestProvider>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    expect(screen.getByText(/Checking session/i)).toBeInTheDocument();
  });
});

describe("LoginPage (password UI enabled)", () => {
  beforeEach(async () => {
    const { isPasswordAuthUiEnabled } = await import("@/auth/passwordAuthUi");
    vi.mocked(isPasswordAuthUiEnabled).mockReturnValue(true);
    vi.mocked(authApi.getBffSession).mockResolvedValue({
      authenticated: false,
      user: null,
      csrf_token: null,
      session_backend: "bearer",
      access_expires_at: null,
    });
  });

  it("shows email/password fields and create-account link", async () => {
    render(
      <QueryTestProvider>
        <MemoryRouter>
          <LoginPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Create one/i })).toHaveAttribute("href", "/register");
    expect(screen.getByRole("button", { name: /^Sign in$/i })).toBeInTheDocument();
  });
});
