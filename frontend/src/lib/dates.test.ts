import { describe, expect, it } from "vitest";
import {
  currentMonth,
  daysAgo,
  formatDate,
  formatRelative,
  formatTime,
  monthRange,
  shiftMonth,
} from "./dates";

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

  it("shows a time of day in India, whatever the browser's zone", () => {
    expect(formatTime("2026-11-05T14:00:00+00:00")).toBe("7:30 pm");
    expect(formatTime("2026-11-05T09:05:00+05:30")).toBe("9:05 am");
  });

  it("describes how long ago", () => {
    const now = Date.parse("2026-11-30T12:00:00Z");
    expect(formatRelative("2026-11-30T11:30:00Z", now)).toBe("30 min ago");
    expect(formatRelative("2026-11-29T10:00:00Z", now)).toBe("yesterday");
  });
});
