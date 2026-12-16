import { describe, expect, it } from "vitest";

import { balanceDelta, parseTargetBalance } from "@/components/accounts/balanceAdjustment";

describe("parseTargetBalance", () => {
  it("returns null for empty or non-finite input", () => {
    expect(parseTargetBalance("")).toBeNull();
    expect(parseTargetBalance("   ")).toBeNull();
    expect(parseTargetBalance("abc")).toBeNull();
    expect(parseTargetBalance("Infinity")).toBeNull();
  });

  it("parses negative and decimal amounts", () => {
    expect(parseTargetBalance("-12.5")).toBe(-12.5);
    expect(parseTargetBalance("308697")).toBe(308697);
  });
});

describe("balanceDelta", () => {
  it("returns the signed change rounded to cents", () => {
    expect(balanceDelta(150, 100)).toBe(50);
    expect(balanceDelta(40, 100)).toBe(-60);
    expect(balanceDelta(100.004, 100)).toBe(0);
  });
});
