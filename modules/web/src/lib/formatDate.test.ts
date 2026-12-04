import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime, formatRelativeTime } from "@/lib/formatDate";

describe("formatDate", () => {
  it("formats a valid ISO date with Intl", () => {
    const formatted = formatDate("2026-01-15T12:00:00.000Z", "en-US");
    expect(formatted).toMatch(/Jan/);
    expect(formatted).toMatch(/15/);
    expect(formatted).toMatch(/2026/);
  });

  it("keeps date-only API strings on the same calendar day", () => {
    // new Date("YYYY-MM-DD") is UTC midnight and shifts west of UTC; we must not.
    expect(formatDate("2026-08-01", "en-US")).toBe("Aug 1, 2026");
  });

  it("returns the original string for invalid dates", () => {
    expect(formatDate("not-a-date")).toBe("not-a-date");
  });
});

describe("formatDateTime", () => {
  it("includes a time component for valid values", () => {
    const formatted = formatDateTime("2026-01-15T15:30:00.000Z", "en-US");
    expect(formatted).toMatch(/2026/);
    expect(formatted.length).toBeGreaterThan("Jan 15, 2026".length);
  });

  it("returns empty string for invalid non-string values", () => {
    expect(formatDateTime(Number.NaN)).toBe("");
  });
});

describe("formatRelativeTime", () => {
  const now = Date.parse("2026-12-03T19:00:00.000Z");

  it("formats minutes, hours and days in the past", () => {
    expect(formatRelativeTime("2026-12-03T18:48:00.000Z", "en-US", now)).toBe("12 minutes ago");
    expect(formatRelativeTime("2026-12-03T16:00:00.000Z", "en-US", now)).toBe("3 hours ago");
    expect(formatRelativeTime("2026-12-01T19:00:00.000Z", "en-US", now)).toBe("2 days ago");
  });

  it("uses the locale's 'now' wording under one minute and clamps future values", () => {
    expect(formatRelativeTime("2026-12-03T18:59:40.000Z", "en-US", now)).toBe("now");
    expect(formatRelativeTime("2026-12-03T19:00:30.000Z", "en-US", now)).toBe("now");
  });

  it("returns the original string for invalid dates", () => {
    expect(formatRelativeTime("not-a-date", "en-US", now)).toBe("not-a-date");
  });
});
