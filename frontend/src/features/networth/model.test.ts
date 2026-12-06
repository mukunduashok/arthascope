import { describe, expect, it } from "vitest";
import { fromEnumKeys, fromOwners, historyChange, toBars } from "./model";

describe("toBars", () => {
  it("sorts largest first, drops empty entries and colours by key", () => {
    const bars = toBars(
      fromEnumKeys<"debt" | "equity" | "gold">({ debt: "10.50", equity: "300", gold: "0" }),
      (key) => `color-${key}`,
    );
    expect(bars.map((b) => [b.key, b.label, b.value, b.color])).toEqual([
      ["equity", "Equity", 300, "color-equity"],
      ["debt", "Debt", 10.5, "color-debt"],
    ]);
  });

  it("colours by rank when asked", () => {
    const bars = toBars(fromOwners([{ owner_id: 1, owner: "Asha", value: "5" }]), (_key, i) => `rank-${i}`);
    expect(bars[0]?.color).toBe("rank-0");
  });
});

describe("fromOwners", () => {
  it("labels accounts nobody owns yet as Unassigned", () => {
    expect(
      fromOwners([
        { owner_id: 4, owner: "Asha", value: "10" },
        { owner_id: null, owner: null, value: "2" },
      ]),
    ).toEqual([
      { key: "4", label: "Asha", value: "10" },
      { key: "null", label: "Unassigned", value: "2" },
    ]);
  });
});

describe("historyChange", () => {
  const points = [{ total: "1000.10" }, { total: "1100.00" }];

  it("is exact against the first point of the history", () => {
    expect(historyChange("1000.30", points)).toEqual({ amount: "0.20", percent: expect.closeTo(0.02, 3) });
  });

  it("needs at least two points", () => {
    expect(historyChange("1000", [])).toBeUndefined();
    expect(historyChange("1000", [{ total: "900" }])).toBeUndefined();
  });

  it("does not divide by a zero start", () => {
    expect(historyChange("50", [{ total: "0" }, { total: "10" }])).toEqual({ amount: "50", percent: 0 });
  });
});
