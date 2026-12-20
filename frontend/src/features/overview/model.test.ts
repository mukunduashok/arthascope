import { describe, expect, it } from "vitest";
import type { Schemas } from "@/api/client";
import { groupAccounts, insightMoves } from "./model";

const account = (id: number, kind: Schemas["OverviewAccountOut"]["kind"]): Schemas["OverviewAccountOut"] => ({
  id,
  name: `A${id}`,
  kind,
  institution: null,
  owner_id: null,
  owner: null,
  balance: null,
  balance_as_of: null,
  month_income: "0",
  month_spending: "0",
});

describe("groupAccounts", () => {
  it("orders sections, merges kinds and drops empty ones", () => {
    const groups = groupAccounts([account(1, "wallet"), account(2, "current"), account(3, "savings")]);
    expect(groups.map((g) => [g.title, g.accounts.map((a) => a.id)])).toEqual([
      ["Bank accounts", [2, 3]],
      ["Wallets & cash", [1]],
    ]);
  });
});

describe("insightMoves", () => {
  const change = (category: string, amount: string, baseline: string) => ({
    category_id: null,
    category,
    amount,
    baseline,
  });
  const categories = [
    change("A", "500", "100"),
    change("B", "300", "200"),
    change("C", "50", "50"),
    change("D", "0", "40"),
    change("E", "10", "400"),
  ];

  it("splits rises and drops, biggest first, and compares the total", () => {
    const moves = insightMoves({
      month: "2026-11",
      spending: "860",
      baseline: "790",
      baseline_start: "2026-08",
      categories,
    });
    expect(moves.rises.map((c) => c.category)).toEqual(["A", "B"]);
    expect(moves.drops.map((c) => c.category)).toEqual(["E", "D"]);
    expect(moves.changePct).toBeCloseTo((70 * 100) / 790);
  });

  it("gives no comparison without a usable baseline", () => {
    const base = { month: "2026-11", spending: "860", baseline_start: "2026-08", categories };
    expect(insightMoves({ ...base, baseline: null })).toMatchObject({ changePct: null, drops: [] });
    expect(insightMoves({ ...base, baseline: null }).rises).toHaveLength(3);
    expect(insightMoves({ ...base, baseline: "0" }).changePct).toBeNull();
  });
});
