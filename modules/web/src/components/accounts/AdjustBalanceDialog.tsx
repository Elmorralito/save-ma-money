import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { adjustAccountBalance } from "@/api/accounts";
import { queryKeys } from "@/api/queryKeys";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatApiError } from "@/lib/formatApiError";
import { formatMoney } from "@/lib/formatMoney";
import type { AccountResponse } from "@/types/domain";
import {
  BALANCE_CORRECTION_DESCRIPTION,
  balanceDelta,
  parseTargetBalance,
} from "./balanceAdjustment";

type AdjustBalanceDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  account: AccountResponse | null;
};

type AdjustBalanceFormProps = {
  account: AccountResponse;
  onOpenChange: (open: boolean) => void;
};

function AdjustBalanceForm({ account, onOpenChange }: AdjustBalanceFormProps) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(String(account.balance));
  const target = parseTargetBalance(draft);
  const delta = target === null ? null : balanceDelta(target, account.balance);
  const isUnchanged = delta === 0;

  const mutation = useMutation({
    mutationFn: async () => {
      if (target === null) {
        throw new Error("Enter a valid amount.");
      }
      return adjustAccountBalance(account.id, {
        target_balance: target,
        description: BALANCE_CORRECTION_DESCRIPTION,
      });
    },
    onSuccess: async (result) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.accounts.lists() }),
        queryClient.invalidateQueries({ queryKey: queryKeys.accounts.detail(account.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.transactions.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.reports.all }),
      ]);
      toast.success(result.transaction ? "Balance corrected" : "Balance already matches");
      onOpenChange(false);
    },
    onError: (err: unknown) => {
      toast.error(formatApiError(err));
    },
  });

  const canSubmit = target !== null && !isUnchanged && !mutation.isPending;

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (canSubmit) {
          mutation.mutate();
        }
      }}
    >
      <div className="grid gap-4 rounded-xl border border-border bg-muted/30 p-4 sm:grid-cols-2">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Current balance
          </p>
          <p className="mt-1 font-semibold tabular-nums">
            {formatMoney(account.balance, account.currency)}
          </p>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="adjust-balance-target">Actual balance</Label>
          <Input
            id="adjust-balance-target"
            type="number"
            inputMode="decimal"
            step="0.01"
            value={draft}
            onChange={(event) => {
              setDraft(event.target.value);
            }}
          />
        </div>
      </div>
      <p className="text-sm text-muted-foreground" aria-live="polite">
        {delta === null
          ? "Enter the balance from your bank or statement."
          : isUnchanged
            ? "Already matches. Nothing will be posted."
            : delta > 0
              ? `Adds ${formatMoney(delta, account.currency)} as a balance correction.`
              : `Removes ${formatMoney(-delta, account.currency)} as a balance correction.`}
      </p>
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            onOpenChange(false);
          }}
        >
          Cancel
        </Button>
        <Button type="submit" disabled={!canSubmit}>
          {mutation.isPending ? "Saving…" : "Correct balance"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/**
 * Dialog that corrects an account balance by posting one ledger transaction for the difference.
 *
 * The correction lands in Transactions under the ``Balance correction`` categories and is
 * excluded from spending and cashflow reports.
 */
export function AdjustBalanceDialog({ open, onOpenChange, account }: AdjustBalanceDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {account ? `Correct balance · ${account.name}` : "Correct balance"}
          </DialogTitle>
          <DialogDescription>
            Match this account
            {account ? ` (${account.currency})` : ""} to your statement by posting one correction
            transaction. It appears in Transactions and is excluded from spending and cashflow
            reports.
          </DialogDescription>
        </DialogHeader>
        {open && account ? (
          <AdjustBalanceForm key={account.id} account={account} onOpenChange={onOpenChange} />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
