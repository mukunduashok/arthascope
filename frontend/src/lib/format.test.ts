import { describe, expect, it } from "vitest";
import { formatCompact, formatMoney } from "./format";

describe("money", () => {
  it("uses Indian digit grouping and a real minus sign", () => {
    expect(formatMoney("4407339.97")).toBe("₹44,07,340");
    expect(formatMoney("-118.5", { paise: true })).toBe("−₹118.50");
    expect(formatMoney(2500, { signed: true })).toBe("+₹2,500");
    expect(formatMoney(null)).toBe("₹0");
  });

  it("shortens to thousands, lakhs and crores", () => {
    expect(formatCompact("4407339.97")).toBe("₹44.07L");
    expect(formatCompact(12_500_000)).toBe("₹1.25Cr");
    expect(formatCompact(8500)).toBe("₹8.5K");
    expect(formatCompact(100000)).toBe("₹1L");
    expect(formatCompact(-950)).toBe("−₹950");
  });
});
