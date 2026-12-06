import { describe, expect, it } from "vitest";
import {
  currentMonth,
  daysAgo,
  formatCompact,
  formatDate,
  formatMoney,
  formatRelative,
  label,
  monthRange,
  shiftMonth,
  subtractDecimals,
  sumDecimals,
} from "./format";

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

describe("exact decimals", () => {
  it("sums without floating point drift", () => {
    expect(0.1 + 0.2).not.toBe(0.3);
    expect(sumDecimals(["0.10", "0.20"])).toBe("0.30");
    expect(sumDecimals(["1234567890123456.78", "0.01"])).toBe("1234567890123456.79");
  });

  it("mixes scales and signs", () => {
    expect(sumDecimals(["100", "-0.5", "-99.75"])).toBe("-0.25");
    expect(sumDecimals(["-0.30", "0.30"])).toBe("0.00");
    expect(sumDecimals([])).toBe("0");
  });

  it("subtracts", () => {
    expect(subtractDecimals("4407339.97", "4400000.00")).toBe("7339.97");
    expect(subtractDecimals("1.5", "2")).toBe("-0.5");
  });

  it("rejects text that is not a decimal", () => {
    expect(() => sumDecimals(["1e3"])).toThrow(RangeError);
  });
});

describe("dates", () => {
  it("never shifts API dates across time zones", () => {
    expect(formatDate("2026-11-01")).toBe("1 Nov 2026");
  });

  it("moves across year boundaries", () => {
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
  });

  it("uses India time for today, whatever the browser's zone", () => {
    // 20:00 UTC on 30 Nov is already 1 Dec in Kolkata (+05:30).
    expect(currentMonth(new Date("2026-11-30T20:00:00Z"))).toBe("2026-12");
    expect(currentMonth(new Date("2026-11-30T18:00:00Z"))).toBe("2026-11");
    expect(daysAgo(0, new Date("2026-11-30T20:00:00Z"))).toBe("2026-12-01");
    expect(daysAgo(30, new Date("2026-12-01T00:00:00Z"))).toBe("2026-11-01");
    expect(daysAgo(1, new Date("2026-01-01T00:00:00Z"))).toBe("2025-12-31");
  });

  it("gives the full month range, including leap years", () => {
    expect(monthRange("2028-02")).toEqual({ since: "2028-02-01", until: "2028-02-29" });
  });

  it("describes how long ago", () => {
    const now = Date.parse("2026-11-30T12:00:00Z");
    expect(formatRelative("2026-11-30T11:30:00Z", now)).toBe("30 min ago");
    expect(formatRelative("2026-11-29T10:00:00Z", now)).toBe("yesterday");
  });
});

it("labels API keys", () => {
  expect(label("mf_folio")).toBe("Mutual funds");
  expect(label("needs_password")).toBe("Needs password");
});
