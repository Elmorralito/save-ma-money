import { describe, expect, it } from "vitest";

import { formatEditableMoney, parseMoneyInput } from "@/lib/moneyInput";

describe("parseMoneyInput", () => {
  it("parses es-CO grouping and decimal separators", () => {
    expect(parseMoneyInput("1.849.671,38", "es-CO")).toBe(1849671.38);
    expect(parseMoneyInput("85540865", "es-CO")).toBe(85540865);
  });

  it("parses en-US grouping and decimal separators", () => {
    expect(parseMoneyInput("1,849,671.38", "en-US")).toBe(1849671.38);
    expect(parseMoneyInput("20833.33", "en-US")).toBe(20833.33);
  });

  it("ignores currency symbols and whitespace", () => {
    expect(parseMoneyInput("$ 1.000.000", "es-CO")).toBe(1000000);
    expect(parseMoneyInput("$1,000", "en-US")).toBe(1000);
  });

  it("treats an empty field as zero", () => {
    expect(parseMoneyInput("", "es-CO")).toBe(0);
    expect(parseMoneyInput("   ", "en-US")).toBe(0);
  });

  it("returns null for partial or malformed input so the last valid amount is kept", () => {
    expect(parseMoneyInput("-", "en-US")).toBeNull();
    expect(parseMoneyInput(".", "en-US")).toBeNull();
    expect(parseMoneyInput("1.2.3", "en-US")).toBeNull();
  });
});

describe("formatEditableMoney", () => {
  it("groups digits without a currency symbol for the locale", () => {
    expect(formatEditableMoney(1849671.38, "es-CO")).toBe("1.849.671,38");
    expect(formatEditableMoney(1849671.38, "en-US")).toBe("1,849,671.38");
  });

  it("round-trips through parseMoneyInput", () => {
    const amount = 85540865;
    expect(parseMoneyInput(formatEditableMoney(amount, "es-CO"), "es-CO")).toBe(amount);
  });
});
