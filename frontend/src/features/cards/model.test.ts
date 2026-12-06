import { describe, expect, it } from "vitest";
import { cycleLink, daysLeft } from "./model";

describe("daysLeft", () => {
  it("counts the days to the cycle's last day", () => {
    expect(daysLeft("2026-12-15", "2026-12-03")).toBe(12);
    expect(daysLeft("2027-01-05", "2026-12-31")).toBe(5);
    expect(daysLeft("2026-12-15", "2026-12-15")).toBe(0);
  });
});

describe("cycleLink", () => {
  it("filters the transactions page to the card and the cycle's dates", () => {
    expect(cycleLink(7, { start: "2026-11-16", end: "2026-12-15" })).toBe(
      "/transactions?account=7&since=2026-11-16&until=2026-12-15",
    );
  });
});
