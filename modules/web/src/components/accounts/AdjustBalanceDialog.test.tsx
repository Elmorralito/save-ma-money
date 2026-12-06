import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as accountsApi from "@/api/accounts";
import { AdjustBalanceDialog } from "@/components/accounts/AdjustBalanceDialog";
import { QueryTestProvider } from "@/test/queryWrapper";
import type { AccountResponse } from "@/types/domain";

vi.mock("@/api/accounts", () => ({
  adjustAccountBalance: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const account: AccountResponse = {
  id: "11111111-1111-1111-1111-111111111111",
  name: "Checking",
  account_kind: "checking",
  ledger_side: "asset",
  currency: "USD",
  fx_rate: 1,
  balance: 100,
  is_active: true,
  include_in_balance: true,
};

describe("AdjustBalanceDialog", () => {
  it("previews the increase and posts the target balance", async () => {
    const user = userEvent.setup();
    vi.mocked(accountsApi.adjustAccountBalance).mockResolvedValue({
      account_id: account.id,
      previous_balance: 100,
      target_balance: 150,
      adjustment_amount: 50,
      currency: "USD",
      new_balance: 150,
      transaction: null,
    });

    render(
      <QueryTestProvider>
        <AdjustBalanceDialog open onOpenChange={vi.fn()} account={account} />
      </QueryTestProvider>,
    );

    const input = screen.getByLabelText("Actual balance");
    await user.clear(input);
    await user.type(input, "150");

    expect(screen.getByText(/Adds .* as a balance correction\./)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Correct balance" }));

    await waitFor(() => {
      expect(accountsApi.adjustAccountBalance).toHaveBeenCalledWith(account.id, {
        target_balance: 150,
        description: "Balance correction",
      });
    });
  });

  it("disables submit when the balance already matches", () => {
    render(
      <QueryTestProvider>
        <AdjustBalanceDialog open onOpenChange={vi.fn()} account={account} />
      </QueryTestProvider>,
    );

    expect(screen.getByText("Already matches. Nothing will be posted.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Correct balance" })).toBeDisabled();
  });
});
