import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as accountsApi from "@/api/accounts";
import * as aiApi from "@/api/ai";
import * as categoriesApi from "@/api/categories";
import * as ingestionApi from "@/api/ingestion";
import { EmailIngestionPage } from "@/pages/EmailIngestionPage";
import { QueryTestProvider } from "@/test/queryWrapper";

vi.mock("@/api/ai", () => ({
  getAIStatus: vi.fn(),
  getAIConfig: vi.fn(),
  updateAIConfig: vi.fn(),
  fetchAIModels: vi.fn(),
  sendAIChat: vi.fn(),
}));

vi.mock("@/api/accounts", () => ({
  listAccounts: vi.fn(),
  getAccount: vi.fn(),
  createAccount: vi.fn(),
  updateAccount: vi.fn(),
  deleteAccount: vi.fn(),
}));

vi.mock("@/api/categories", () => ({
  listCategories: vi.fn(),
  getCategory: vi.fn(),
  createCategory: vi.fn(),
  updateCategory: vi.fn(),
  deleteCategory: vi.fn(),
}));

vi.mock("@/api/ingestion", () => ({
  getGmailStatus: vi.fn(),
  getLatestIngestionRun: vi.fn(),
  listIngestionRuns: vi.fn(),
  listIngestionConnections: vi.fn(),
  gmailOAuthStartUrl: vi.fn(() => "/api/v1/ingestion/gmail/oauth/start"),
  upsertEmailIngestionConnection: vi.fn(),
  disconnectGmailConnection: vi.fn(),
  testEmailParse: vi.fn(),
}));

beforeEach(() => {
  vi.mocked(ingestionApi.getGmailStatus).mockResolvedValue({
    state: "not_connected",
    access_enabled: false,
    error_code: null,
    message: null,
    mailbox_email: null,
    checked_at: new Date().toISOString(),
  });
  vi.mocked(aiApi.getAIConfig).mockResolvedValue({
    enabled: true,
    mode: "sidecar",
    default_connection: "cli:agy",
    model: null,
    base_url: null,
    include_financial_context_by_default: true,
    reports_ai_enabled: true,
    payment_dues_ai_enabled: true,
    cli_permission_granted: true,
    lan_permission_granted: true,
    api_permission_granted: true,
    has_api_key: false,
    api_key_hint: null,
  });
  vi.mocked(accountsApi.listAccounts).mockResolvedValue({
    items: [
      {
        id: "11111111-1111-1111-1111-111111111111",
        name: "Nu Cuenta",
        account_kind: "checking",
        ledger_side: "asset",
        currency: "COP",
        fx_rate: 1,
        balance: 500000,
        is_active: true,
        include_in_balance: true,
      },
    ],
    limit: 100,
    skip: 0,
    total: 1,
  });
  vi.mocked(categoriesApi.listCategories).mockResolvedValue({
    items: [
      {
        id: "22222222-2222-2222-2222-222222222222",
        name: "Food",
        category_type: "expense",
        is_active: true,
      },
    ],
    limit: 100,
    skip: 0,
    total: 1,
  });
  vi.mocked(ingestionApi.listIngestionConnections).mockResolvedValue({
    items: [],
    limit: 20,
    skip: 0,
    total: 0,
  });
  vi.mocked(ingestionApi.testEmailParse).mockResolvedValue({
    matched: true,
    matched_rule_name: "Nu default",
    parser_used: "nu-email",
    transaction_type: "transfer",
    amount: 1975723,
    currency: "COP",
    description: "Pago tarjeta Nu",
    default_account_id: "11111111-1111-1111-1111-111111111111",
    default_category_id: "22222222-2222-2222-2222-222222222222",
    error: null,
  });
  vi.mocked(ingestionApi.upsertEmailIngestionConnection).mockResolvedValue({
    id: "99999999-9999-9999-9999-999999999999",
    provider: "email",
    flow_name: "papita-email-ingestion",
    enabled: true,
    lookback_hours: 72,
    email_senders: ["notificacionesbancolombia.com"],
    email_subjects: [],
    email_source_label: "INBOX",
    email_query: null,
    parsing_rules: [],
    gmail_connected_email: null,
    gmail_access_enabled: false,
    gmail_connected: false,
    created_at: null,
    updated_at: null,
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("EmailIngestionPage", () => {
  it("renders parser sandbox, switches bank samples, runs dry-run parse test, and adds sender", async () => {
    const user = userEvent.setup();

    render(
      <QueryTestProvider>
        <MemoryRouter>
          <EmailIngestionPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Live Parser Sandbox")).toBeInTheDocument();
    });

    const bancolombiaBtns = screen.getAllByRole("button", { name: /Bancolombia/i });
    const firstBtn = bancolombiaBtns[0];
    const lastBtn = bancolombiaBtns[bancolombiaBtns.length - 1];
    if (!firstBtn || !lastBtn) throw new Error("Missing Bancolombia buttons");
    await user.click(firstBtn);
    await user.click(lastBtn);
    await user.click(screen.getByRole("button", { name: /Run test/i }));

    await waitFor(() => {
      expect(ingestionApi.testEmailParse).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByText(/Pago tarjeta Nu/i)).toBeInTheDocument();

    for (const cb of screen.queryAllByRole("checkbox")) {
      fireEvent.click(cb);
    }
    for (const tb of screen.queryAllByRole("textbox")) {
      fireEvent.change(tb, { target: { value: "alerts.example.com" } });
    }
    for (const sb of screen.queryAllByRole("spinbutton")) {
      fireEvent.change(sb, { target: { value: "48" } });
    }
    for (const btn of screen.getAllByRole("button", { name: /^Add$/i })) {
      await user.click(btn);
    }
    const saveBtn = screen.queryByRole("button", { name: /Save email settings|Save changes/i });
    if (saveBtn) {
      await user.click(saveBtn);
    }
  });

  it("explains when Google consent left the Gmail permission unchecked", async () => {
    render(
      <QueryTestProvider>
        <MemoryRouter initialEntries={["/settings?tab=integrations&gmail=scope_missing"]}>
          <EmailIngestionPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(/permission was left unchecked/i);
    expect(screen.getByRole("button", { name: "Connect" })).toBeEnabled();
  });

  it("lets a connected user re-grant access with Reconnect", async () => {
    vi.mocked(ingestionApi.listIngestionConnections).mockResolvedValue({
      items: [
        {
          id: "99999999-9999-9999-9999-999999999999",
          provider: "email",
          flow_name: "papita-email-ingestion",
          enabled: true,
          lookback_hours: 72,
          email_senders: ["nu.com.co"],
          email_subjects: [],
          email_source_label: null,
          email_query: null,
          parsing_rules: [],
          gmail_connected_email: "me@example.com",
          gmail_access_enabled: false,
          gmail_connected: true,
          created_at: null,
          updated_at: null,
        },
      ],
      limit: 20,
      skip: 0,
      total: 1,
    });

    render(
      <QueryTestProvider>
        <MemoryRouter>
          <EmailIngestionPage />
        </MemoryRouter>
      </QueryTestProvider>,
    );

    expect(await screen.findByRole("button", { name: "Reconnect" })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Revoke/i })).toBeInTheDocument();
    expect(screen.getByText(/polling is paused/i)).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Last Gmail sync" })).not.toBeInTheDocument();
  });

  describe("last sync marker", () => {
    const connectedConnection = {
      id: "99999999-9999-9999-9999-999999999999",
      provider: "email",
      flow_name: "papita-email-ingestion",
      enabled: true,
      lookback_hours: 72,
      email_senders: ["nu.com.co"],
      email_subjects: [],
      email_source_label: null,
      email_query: null,
      parsing_rules: [],
      gmail_connected_email: "me@example.com",
      gmail_access_enabled: true,
      gmail_connected: true,
      created_at: null,
      updated_at: null,
    };

    const baseRun = {
      id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
      connection_id: connectedConnection.id,
      status: "succeeded",
      started_at: new Date(Date.now() - 12 * 60_000 - 2_000).toISOString(),
      finished_at: new Date(Date.now() - 12 * 60_000).toISOString(),
      fetched: 5,
      created: 3,
      updated: 1,
      reactivated: 0,
      failed: 0,
      dead_lettered: 0,
      acknowledged: 5,
      dry_run_skipped: 0,
    };

    function renderPage() {
      render(
        <QueryTestProvider>
          <MemoryRouter>
            <EmailIngestionPage />
          </MemoryRouter>
        </QueryTestProvider>,
      );
    }

    beforeEach(() => {
      vi.mocked(ingestionApi.listIngestionConnections).mockResolvedValue({
        items: [connectedConnection],
        limit: 20,
        skip: 0,
        total: 1,
      });
    });

    it("shows when the last ingestion ran, its status, and counts", async () => {
      vi.mocked(ingestionApi.getLatestIngestionRun).mockResolvedValue(baseRun);

      renderPage();

      const marker = await screen.findByRole("status", { name: "Last Gmail sync" });
      await waitFor(() => {
        expect(marker).toHaveTextContent("Last sync 12 minutes ago");
      });
      expect(marker).toHaveTextContent("Succeeded");
      expect(marker).toHaveTextContent("5 fetched · 4 saved");
      expect(ingestionApi.getLatestIngestionRun).toHaveBeenCalledWith(
        expect.objectContaining({ connection_id: connectedConnection.id }),
      );
    });

    it("flags failed runs and runs that need attention", async () => {
      vi.mocked(ingestionApi.getLatestIngestionRun).mockResolvedValue({
        ...baseRun,
        status: "failed",
        fetched: 0,
        created: 0,
        updated: 0,
        failed: 1,
        dead_lettered: 2,
      });

      renderPage();

      const marker = await screen.findByRole("status", { name: "Last Gmail sync" });
      await waitFor(() => {
        expect(marker).toHaveTextContent("Failed");
      });
      expect(marker).toHaveTextContent("3 need attention");
    });

    it("explains when no sync has been recorded yet", async () => {
      vi.mocked(ingestionApi.getLatestIngestionRun).mockResolvedValue(null);

      renderPage();

      expect(await screen.findByText(/No sync recorded yet/i)).toBeInTheDocument();
    });
  });

  describe("gmail api status marker", () => {
    const connectedConnection = {
      id: "99999999-9999-9999-9999-999999999999",
      provider: "email",
      flow_name: "papita-email-ingestion",
      enabled: true,
      lookback_hours: 72,
      email_senders: ["nu.com.co"],
      email_subjects: [],
      email_source_label: null,
      email_query: null,
      parsing_rules: [],
      gmail_connected_email: "me@example.com",
      gmail_access_enabled: true,
      gmail_connected: true,
      created_at: null,
      updated_at: null,
    };

    function renderPage() {
      render(
        <QueryTestProvider>
          <MemoryRouter>
            <EmailIngestionPage />
          </MemoryRouter>
        </QueryTestProvider>,
      );
    }

    beforeEach(() => {
      vi.mocked(ingestionApi.listIngestionConnections).mockResolvedValue({
        items: [connectedConnection],
        limit: 20,
        skip: 0,
        total: 1,
      });
      vi.mocked(ingestionApi.getLatestIngestionRun).mockResolvedValue(null);
    });

    it("confirms access is allowed and the Gmail API accepted the token", async () => {
      vi.mocked(ingestionApi.getGmailStatus).mockResolvedValue({
        state: "ok",
        access_enabled: true,
        error_code: null,
        message: null,
        mailbox_email: "me@example.com",
        checked_at: new Date().toISOString(),
      });

      renderPage();

      const marker = await screen.findByRole("status", { name: "Gmail API status" });
      await waitFor(() => {
        expect(marker).toHaveTextContent("Connected to Gmail API");
      });
      expect(marker).toHaveTextContent("Access allowed");
      expect(marker).toHaveTextContent("me@example.com");
      expect(marker).toHaveTextContent(/Checked/);
    });

    it("shows an actionable message when the Gmail API is not enabled", async () => {
      vi.mocked(ingestionApi.getGmailStatus).mockResolvedValue({
        state: "error",
        access_enabled: true,
        error_code: "api_disabled",
        message: "Gmail API is not enabled on the Google Cloud project",
        mailbox_email: null,
        checked_at: new Date().toISOString(),
      });

      renderPage();

      const marker = await screen.findByRole("status", { name: "Gmail API status" });
      await waitFor(() => {
        expect(marker).toHaveTextContent("Gmail API error");
      });
      expect(marker).toHaveTextContent(/Enable it, then click Re-check/);
      expect(marker).not.toHaveTextContent("Connected to Gmail API");
    });

    it("marks access as blocked and does not claim API connectivity when the toggle is off", async () => {
      vi.mocked(ingestionApi.getGmailStatus).mockResolvedValue({
        state: "disabled",
        access_enabled: false,
        error_code: null,
        message: null,
        mailbox_email: null,
        checked_at: new Date().toISOString(),
      });

      renderPage();

      const marker = await screen.findByRole("status", { name: "Gmail API status" });
      await waitFor(() => {
        expect(marker).toHaveTextContent("Access blocked");
      });
      expect(marker).toHaveTextContent("Not checked");
      expect(marker).not.toHaveTextContent("Connected to Gmail API");
    });
  });
});
