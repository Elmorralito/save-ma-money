import type { FocusEvent, InputHTMLAttributes } from "react";
import { useState } from "react";

import { Input } from "@/components/ui/input";
import { formatMoney } from "@/lib/formatMoney";
import { formatEditableMoney, parseMoneyInput } from "@/lib/moneyInput";
import { cn } from "@/lib/utils";

type MoneyInputProps = Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "type" | "value" | "defaultValue" | "onChange" | "min" | "max" | "step"
> & {
  /** Amount in major currency units. */
  value: number;
  /** Receives every parseable edit; partial input stays on screen without being emitted. */
  onValueChange: (value: number) => void;
  /** ISO 4217 code, e.g. `COP`. */
  currency: string;
  /** App locale tag, e.g. `es-CO`. */
  locale: string;
};

/**
 * Text input for money amounts with locale-aware grouping.
 *
 * Unfocused, the field shows the same currency format as the rest of the app. Focused, it shows grouped
 * digits the user can edit. Values are right-aligned with tabular numerals so columns of amounts line up.
 *
 * Args:
 *   value: Current amount in major currency units.
 *   onValueChange: Callback invoked with each valid parsed amount.
 *   currency: ISO 4217 currency code.
 *   locale: App locale tag.
 *
 * Returns:
 *   A text input element configured for money entry.
 */
export function MoneyInput({
  value,
  onValueChange,
  currency,
  locale,
  className,
  onFocus,
  onBlur,
  ...inputProps
}: MoneyInputProps) {
  const [draft, setDraft] = useState<string | null>(null);

  const handleFocus = (event: FocusEvent<HTMLInputElement>) => {
    setDraft(formatEditableMoney(value, locale));
    onFocus?.(event);
  };

  const handleBlur = (event: FocusEvent<HTMLInputElement>) => {
    setDraft(null);
    onBlur?.(event);
  };

  return (
    <Input
      {...inputProps}
      type="text"
      inputMode="decimal"
      autoComplete="off"
      className={cn("text-right tabular-nums", className)}
      value={draft ?? formatMoney(value, currency, locale)}
      onFocus={handleFocus}
      onBlur={handleBlur}
      onChange={(event) => {
        const text = event.target.value;
        setDraft(text);
        const parsed = parseMoneyInput(text, locale);
        if (parsed !== null) {
          onValueChange(parsed);
        }
      }}
    />
  );
}
