import { describe, expect, it } from "vitest";
import type { Schemas } from "@/api/client";
import { groupAccounts } from "./model";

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
