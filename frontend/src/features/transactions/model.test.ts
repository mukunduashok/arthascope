import { describe, expect, it } from "vitest";
import type { Schemas } from "@/api/client";
import { byDay, groupByKind, isFiltered, toApiFilters } from "./model";

const txn = (id: number, occurred_on: string): Schemas["TransactionOut"] => ({
  id,
  occurred_on,
  amount: "-10.00",
  description: `txn ${id}`,
  account_id: 1,
  account: "Test account",
  merchant: null,
  category: null,
  category_source: null,
  payment_method: null,
  notes: null,
  excluded: false,
});

describe("byDay", () => {
  it("groups by day, keeping the order of days and of rows within a day", () => {
    const rows = [txn(1, "2026-11-02"), txn(2, "2026-11-01"), txn(3, "2026-11-02"), txn(4, "2026-11-01")];
    expect(byDay(rows).map(([day, txs]) => [day, txs.map((t) => t.id)])).toEqual([
      ["2026-11-02", [1, 3]],
      ["2026-11-01", [2, 4]],
    ]);
  });

  it("has no groups without rows", () => {
    expect(byDay([])).toEqual([]);
  });
});

describe("toApiFilters", () => {
  const none = { category: "", account: "", since: "", until: "", q: "" };

  it("leaves unset filters out", () => {
    expect(toApiFilters(none)).toEqual({
      uncategorised: undefined,
      category_id: undefined,
      account_id: undefined,
      since: undefined,
      until: undefined,
      q: undefined,
    });
  });

  it("trims the search words and drops blank ones", () => {
    expect(toApiFilters({ ...none, q: "  big basket " }).q).toBe("big basket");
    expect(toApiFilters({ ...none, q: "   " }).q).toBeUndefined();
  });

  it("turns ids into numbers", () => {
    expect(toApiFilters({ ...none, category: "7", account: "3", since: "2026-11-01" })).toMatchObject({
      category_id: 7,
      account_id: 3,
      since: "2026-11-01",
    });
  });

  it("asks for uncategorised transactions instead of a category", () => {
    const filters = toApiFilters({ ...none, category: "uncategorised" });
    expect(filters.uncategorised).toBe(true);
    expect(filters.category_id).toBeUndefined();
  });
});

describe("isFiltered", () => {
  const none = { category: "", account: "", since: "", until: "", q: "" };

  it("is false only when no control is set", () => {
    expect(isFiltered(none)).toBe(false);
    expect(isFiltered({ ...none, q: " " })).toBe(false);
    expect(isFiltered({ ...none, q: "tea" })).toBe(true);
    expect(isFiltered({ ...none, since: "2026-11-01" })).toBe(true);
  });
});

describe("groupByKind", () => {
  it("groups categories by kind, kinds in alphabetical order", () => {
    const category = (id: number, kind: Schemas["CategoryKind"]) => ({
      id,
      name: `Category ${id}`,
      kind,
      transactions: 0,
    });
    const groups = groupByKind([category(1, "income"), category(2, "expense"), category(3, "income")]);
    expect(groups.map(([kind, cs]) => [kind, cs.map((c) => c.id)])).toEqual([
      ["expense", [2]],
      ["income", [1, 3]],
    ]);
  });
});
