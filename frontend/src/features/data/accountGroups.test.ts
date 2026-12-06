import { describe, expect, it } from "vitest";
import type { Schemas } from "@/api/client";
import { ALL_OWNERS, groupAccounts, UNASSIGNED } from "./accountGroups";

const account = (
  id: number,
  kind: Schemas["AccountKind"],
  owner_id: number | null,
): Schemas["LedgerAccountOut"] => ({
  id,
  name: `Account ${id}`,
  nickname: null,
  kind,
  institution: null,
  owner_id,
  owner: null,
  is_card_only: false,
  debit_cards: [],
  statement_day: null,
});

const accounts = [
  account(1, "savings", 10),
  account(2, "credit_card", 20),
  account(3, "savings", null),
  account(4, "savings", 20),
];

describe("groupAccounts", () => {
  it("groups by kind in order of first appearance", () => {
    const groups = groupAccounts(accounts, ALL_OWNERS);
    expect(groups.map((g) => [g.kind, g.rows.map((a) => a.id)])).toEqual([
      ["savings", [1, 3, 4]],
      ["credit_card", [2]],
    ]);
  });

  it("filters rows by owner but keeps every account of the kind in `all`", () => {
    const [savings] = groupAccounts(accounts, "20");
    expect(savings?.rows.map((a) => a.id)).toEqual([4]);
    expect(savings?.all.map((a) => a.id)).toEqual([1, 3, 4]);
  });

  it("finds accounts nobody owns and drops kinds without a match", () => {
    const groups = groupAccounts(accounts, UNASSIGNED);
    expect(groups.map((g) => [g.kind, g.rows.map((a) => a.id)])).toEqual([["savings", [3]]]);
  });
});
