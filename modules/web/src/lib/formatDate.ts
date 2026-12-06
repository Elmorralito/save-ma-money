/** Parse display values without shifting calendar dates across timezones. */
function toDisplayDate(value: string | number | Date): Date | null {
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value;
  }
  if (typeof value === "number") {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }
  // Date-only API strings are calendar dates — parse as local Y/M/D, not UTC midnight.
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed);
  if (dateOnly) {
    const year = Number(dateOnly[1]);
    const month = Number(dateOnly[2]);
    const day = Number(dateOnly[3]);
    const local = new Date(year, month - 1, day);
    return Number.isNaN(local.getTime()) ? null : local;
  }
  const date = new Date(trimmed);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Format a date for display (presentation only — no period math). */
export function formatDate(value: string | number | Date, locale?: string): string {
  const date = toDisplayDate(value);
  if (date === null) {
    return typeof value === "string" ? value : "";
  }
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(date);
  } catch {
    return date.toISOString().slice(0, 10);
  }
}

/** Format a date-time for display (presentation only). */
export function formatDateTime(value: string | number | Date, locale?: string): string {
  const date = toDisplayDate(value);
  if (date === null) {
    return typeof value === "string" ? value : "";
  }
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(
      date,
    );
  } catch {
    return date.toISOString();
  }
}

const RELATIVE_UNITS: ReadonlyArray<{ unit: Intl.RelativeTimeFormatUnit; seconds: number }> = [
  { unit: "day", seconds: 86_400 },
  { unit: "hour", seconds: 3_600 },
  { unit: "minute", seconds: 60 },
];

/**
 * Format how long ago (or from now) a timestamp is, e.g. "12 minutes ago" (presentation only).
 *
 * Values under one minute resolve to the locale's "now" wording. Future timestamps (clock skew)
 * are clamped to "now" so a freshly written server time never renders as "in 2 seconds".
 */
export function formatRelativeTime(
  value: string | number | Date,
  locale?: string,
  now: number = Date.now(),
): string {
  const date = toDisplayDate(value);
  if (date === null) {
    return typeof value === "string" ? value : "";
  }
  const elapsedSeconds = Math.max(0, Math.round((now - date.getTime()) / 1000));
  const match = RELATIVE_UNITS.find(({ seconds }) => elapsedSeconds >= seconds);
  try {
    const formatter = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
    if (match === undefined) {
      return formatter.format(0, "second");
    }
    return formatter.format(-Math.floor(elapsedSeconds / match.seconds), match.unit);
  } catch {
    return date.toISOString();
  }
}
