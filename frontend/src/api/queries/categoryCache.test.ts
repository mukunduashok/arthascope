import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import type { Schemas } from "../client";
import { applyCategory, restoreCategories, type TransactionPages, withCategory } from "./categoryCache";

const txn = (id: number, category: string | null): Schemas["TransactionOut"] => ({
  id,
  occurred_on: "2026-11-01",
  occurred_at: null,
  amount: "-10.00",
  description: `txn ${id}`,
  account_id: 1,
  account: "Test account",
  merchant: null,
  category,
  category_source: "rule",
  payment_method: null,
  notes: null,
  tags: [],
  excluded: false,
});

const pages = (): TransactionPages => ({
  pages: [[txn(1, "Food")], [txn(2, "Food"), txn(3, null)]],
  pageParams: [0, 50],
});

describe("withCategory", () => {
  it("changes only the one transaction and marks it as set by the user", () => {
    const next = withCategory(pages(), 2, "Travel");
    expect(next?.pages.flat().map((t) => [t.id, t.category, t.category_source])).toEqual([
      [1, "Food", "rule"],
      [2, "Travel", "user"],
      [3, null, "rule"],
    ]);
  });

  it("can clear the category", () => {
    expect(withCategory(pages(), 1, null)?.pages[0]?.[0]?.category).toBeNull();
  });

  it("leaves lists that are not loaded alone", () => {
    expect(withCategory(undefined, 1, "Travel")).toBeUndefined();
  });
});

describe("optimistic category update", () => {
  it("updates every cached list and restores them on rollback", async () => {
    const client = new QueryClient();
    client.setQueryData(["transactions", { since: "2026-11-01" }], pages());
    client.setQueryData(["transactions", {}], pages());
    client.setQueryData(["categories"], ["untouched"]);

    const before = await applyCategory(client, 3, "Travel");

    for (const [key] of before) {
      const data = client.getQueryData<TransactionPages>(key);
      expect(data?.pages[1]?.[1]).toMatchObject({ category: "Travel", category_source: "user" });
    }
    expect(client.getQueryData(["categories"])).toEqual(["untouched"]);

    restoreCategories(client, before);

    for (const [key] of before) {
      expect(client.getQueryData<TransactionPages>(key)).toEqual(pages());
    }
  });
});
