/**
 * Format a currency amount for display (presentation only — no ledger math).
 *
 * @param locale - BCP 47 tag from the app locale; falls back to the browser default so that
 *   COP/USD render with the user's chosen grouping (e.g. `-$ 222.602` in es-CO instead of `-COP 222,602`).
 */
export function formatMoney(balance: number, currency: string, locale?: string): string {
  try {
    return new Intl.NumberFormat(locale, { style: "currency", currency }).format(balance);
  } catch {
    return `${balance.toFixed(2)} ${currency}`;
  }
}
