/** Pure helpers for the Adjust balance flow (kept apart from the component for fast refresh). */

/** Ledger note stored on the correcting transaction; report paths key off the category, not this text. */
export const BALANCE_CORRECTION_DESCRIPTION = "Balance correction";

/**
 * Parse the target input into a finite number.
 *
 * @param raw - Raw text from the number input.
 * @returns The parsed amount, or ``null`` when the input is empty or not finite.
 */
export function parseTargetBalance(raw: string): number | null {
  if (raw.trim() === "") {
    return null;
  }
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

/**
 * Signed difference between the target and current balance, rounded to cents.
 *
 * @param target - Desired balance.
 * @param current - Balance the API currently reports.
 * @returns Change to apply; positive adds, negative removes.
 */
export function balanceDelta(target: number, current: number): number {
  return Math.round((target - current) * 100) / 100;
}
