import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { invalidateAfterTemplateWrite } from "@/api/invalidateLedger";
import { accountsListQueryOptions, categoriesListQueryOptions } from "@/api/queries";
import { createTransactionTemplate, updateTransactionTemplate } from "@/api/transactionTemplates";
import {
  emptyPaymentDueFormState,
  paymentDueFormFromResponse,
  toTransactionTemplateCreate,
  toTransactionTemplateUpdate,
  type PaymentDueFormState,
  type PaymentDueSchedule,
} from "@/components/paymentDues/paymentDueFormState";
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
import { NativeSelect } from "@/components/ui/native-select";
import { useLocale } from "@/i18n/LocaleProvider";
import { formatApiError } from "@/lib/formatApiError";
import type { TransactionTemplateResponse } from "@/types/domain";

const PICKER_PARAMS = { limit: 100, skip: 0 } as const;

type PaymentDueFormDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: "create" | "edit";
  template?: TransactionTemplateResponse | null;
};

type PaymentDueFormBodyProps = {
  mode: "create" | "edit";
  template?: TransactionTemplateResponse | null;
  onOpenChange: (open: boolean) => void;
};

function PaymentDueFormBody({ mode, template, onOpenChange }: PaymentDueFormBodyProps) {
  const queryClient = useQueryClient();
  const { messages } = useLocale();
  const fm = messages.paymentDues.form;
  const accountsQuery = useQuery(accountsListQueryOptions(PICKER_PARAMS));
  const categoriesQuery = useQuery(categoriesListQueryOptions(PICKER_PARAMS));
  const [form, setForm] = useState<PaymentDueFormState>(() =>
    mode === "edit" && template ? paymentDueFormFromResponse(template) : emptyPaymentDueFormState(),
  );
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: async () => {
      if (mode === "create") {
        return createTransactionTemplate(toTransactionTemplateCreate(form));
      }
      if (!template) {
        throw new Error("Missing payment due");
      }
      return updateTransactionTemplate(template.id, toTransactionTemplateUpdate(form));
    },
    onSuccess: async (saved) => {
      await invalidateAfterTemplateWrite(queryClient, { templateId: saved.id });
      toast.success(mode === "create" ? fm.createdToast : fm.updatedToast);
      onOpenChange(false);
    },
    onError: (err: unknown) => {
      setError(formatApiError(err));
      toast.error(formatApiError(err));
    },
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    try {
      if (mode === "create") {
        toTransactionTemplateCreate(form);
      } else {
        toTransactionTemplateUpdate(form);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : fm.invalidForm);
      return;
    }
    mutation.mutate();
  }

  function patch(partial: Partial<PaymentDueFormState>) {
    setForm((prev) => ({ ...prev, ...partial }));
  }

  const idPrefix = mode === "create" ? "due-create" : "due-edit";
  const accounts = accountsQuery.data?.items ?? [];
  const categories = categoriesQuery.data?.items ?? [];
  const linkedAccount = accounts.find((account) => account.id === form.from_account_id);

  return (
    <form className="space-y-4" onSubmit={onSubmit}>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-name`}>{fm.name}</Label>
        <Input
          id={`${idPrefix}-name`}
          value={form.name}
          onChange={(event) => {
            patch({ name: event.target.value });
          }}
          placeholder={fm.namePlaceholder}
          required
        />
      </div>

      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-description`}>{fm.descriptionField}</Label>
        <Input
          id={`${idPrefix}-description`}
          value={form.description}
          onChange={(event) => {
            patch({ description: event.target.value });
          }}
        />
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-category`}>{fm.category}</Label>
          <NativeSelect
            id={`${idPrefix}-category`}
            value={form.category_id}
            onChange={(event) => {
              patch({ category_id: event.target.value });
            }}
            required
          >
            <option value="">{fm.selectCategory}</option>
            {categories.map((category) => (
              <option key={category.id} value={category.id}>
                {category.name}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-from-account`}>{fm.payFrom}</Label>
          <NativeSelect
            id={`${idPrefix}-from-account`}
            value={form.from_account_id}
            onChange={(event) => {
              patch({ from_account_id: event.target.value });
            }}
          >
            <option value="">{fm.notSet}</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </NativeSelect>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-amount`}>{fm.plannedAmount}</Label>
          <div className="flex items-center gap-2">
            <Input
              id={`${idPrefix}-amount`}
              inputMode="decimal"
              value={form.planned_amount}
              onChange={(event) => {
                patch({ planned_amount: event.target.value });
              }}
              aria-describedby={`${idPrefix}-currency-hint`}
              required
            />
            {linkedAccount ? (
              <span
                id={`${idPrefix}-currency-hint`}
                className="shrink-0 rounded-md border border-border bg-muted/40 px-2 py-1.5 text-xs font-medium tabular-nums text-muted-foreground"
              >
                {linkedAccount.currency}
              </span>
            ) : null}
          </div>
          {linkedAccount ? null : (
            <p id={`${idPrefix}-currency-hint`} className="text-xs text-muted-foreground">
              {fm.currencyFollowsAccount}
            </p>
          )}
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-schedule`}>{fm.schedule}</Label>
          <NativeSelect
            id={`${idPrefix}-schedule`}
            value={form.schedule}
            onChange={(event) => {
              patch({ schedule: event.target.value as PaymentDueSchedule });
            }}
          >
            <option value="recurring">{fm.recurring}</option>
            <option value="one_off">{fm.oneOffDeadline}</option>
          </NativeSelect>
        </div>
      </div>

      {form.schedule === "recurring" ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor={`${idPrefix}-planned-day`}>{fm.dayOfMonth}</Label>
            <Input
              id={`${idPrefix}-planned-day`}
              inputMode="numeric"
              value={form.planned_day}
              onChange={(event) => {
                patch({ planned_day: event.target.value });
              }}
              disabled={form.use_month_end}
              required={!form.use_month_end}
            />
          </div>
          <div className="flex items-end gap-2 pb-2">
            <input
              id={`${idPrefix}-month-end`}
              type="checkbox"
              checked={form.use_month_end}
              onChange={(event) => {
                patch({ use_month_end: event.target.checked });
              }}
            />
            <Label htmlFor={`${idPrefix}-month-end`}>{fm.useMonthEnd}</Label>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-due-date`}>{fm.dueDate}</Label>
          <Input
            id={`${idPrefix}-due-date`}
            type="date"
            value={form.due_date}
            onChange={(event) => {
              patch({ due_date: event.target.value });
            }}
            required
          />
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-remind`}>{fm.remindDaysBefore}</Label>
          <Input
            id={`${idPrefix}-remind`}
            inputMode="numeric"
            value={form.remind_days_before}
            onChange={(event) => {
              patch({ remind_days_before: event.target.value });
            }}
            placeholder={fm.optional}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`${idPrefix}-tags`}>{fm.tags}</Label>
          <Input
            id={`${idPrefix}-tags`}
            value={form.tags}
            onChange={(event) => {
              patch({ tags: event.target.value });
            }}
            placeholder={fm.tagsPlaceholder}
          />
        </div>
      </div>

      {mode === "edit" ? (
        <div className="flex items-center gap-2">
          <input
            id={`${idPrefix}-active`}
            type="checkbox"
            checked={form.is_active}
            onChange={(event) => {
              patch({ is_active: event.target.checked });
            }}
          />
          <Label htmlFor={`${idPrefix}-active`}>{fm.active}</Label>
        </div>
      ) : null}

      {error ? (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      ) : null}

      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            onOpenChange(false);
          }}
        >
          {fm.cancel}
        </Button>
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? fm.saving : fm.save}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function PaymentDueFormDialog({
  open,
  onOpenChange,
  mode,
  template,
}: PaymentDueFormDialogProps) {
  const { messages } = useLocale();
  const fm = messages.paymentDues.form;
  const formKey = mode === "edit" ? (template?.id ?? "edit") : "create";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{mode === "create" ? fm.createTitle : fm.editTitle}</DialogTitle>
          <DialogDescription>{fm.description}</DialogDescription>
        </DialogHeader>
        {open ? (
          <PaymentDueFormBody
            key={formKey}
            mode={mode}
            template={template}
            onOpenChange={onOpenChange}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
