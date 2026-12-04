/**
 * Locale-aware helpers for editable money fields (presentation only — no ledger math).
 *
 * Money inputs cannot be `type="number"` if they should show grouping separators, so they are text inputs
 * that parse the locale's own separators (e.g. `.` for thousands and `,` for decimals in `es-CO`).
 */

type NumberSeparators = { group: string; decimal: string };

const FALLBACK_SEPARATORS: NumberSeparators = { group: ",", decimal: "." };

/**
 * Resolve the thousands and decimal separators a locale uses for numbers.
 *
 * Args:
 *   locale: BCP 47 tag from the app locale.
 *
 * Returns:
 *   The group and decimal separator strings for that locale, falling back to `,` and `.`.
 */
function getNumberSeparators(locale: string): NumberSeparators {
  try {
    const parts = new Intl.NumberFormat(locale).formatToParts(12345.6);
    return {
      group: parts.find((part) => part.type === "group")?.value ?? FALLBACK_SEPARATORS.group,
      decimal: parts.find((part) => part.type === "decimal")?.value ?? FALLBACK_SEPARATORS.decimal,
    };
  } catch {
    return FALLBACK_SEPARATORS;
  }
}

/**
 * Format an amount as grouped digits without a currency symbol, for use while the field is focused.
 *
 * Args:
 *   value: Amount in major currency units.
 *   locale: BCP 47 tag from the app locale.
 *
 * Returns:
 *   The amount with the locale's grouping and up to two decimal places.
 */
export function formatEditableMoney(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value);
}

/**
 * Parse text typed into a money field using the locale's separators.
 *
 * Currency symbols and whitespace are ignored. An empty field parses as `0`, matching the previous
 * `Number("")` behaviour of the numeric inputs. Partial input such as `-` or `.` returns `null` so the
 * caller can keep the last valid amount while the user is still typing.
 *
 * Args:
 *   text: Raw text from the input element.
 *   locale: BCP 47 tag from the app locale.
 *
 * Returns:
 *   The parsed amount, `0` for an empty field, or `null` when the text is not yet a valid amount.
 *
 * Examples:
 *   parseMoneyInput("1.849.671,38", "es-CO") // 1849671.38
 *   parseMoneyInput("1,849,671.38", "en-US") // 1849671.38
 */
export function parseMoneyInput(text: string, locale: string): number | null {
  const { group, decimal } = getNumberSeparators(locale);
  const normalized = text
    .replace(/[\s\u00a0\u202f]/g, "")
    .split(group)
    .join("")
    .split(decimal)
    .join(".")
    .replace(/[^\d.-]/g, "");

  if (normalized === "") {
    return 0;
  }
  if (!/\d/.test(normalized) || !/^-?\d*\.?\d*$/.test(normalized)) {
    return null;
  }
  return Number(normalized);
}
