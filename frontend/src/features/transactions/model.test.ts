import { describe, expect, it } from "vitest";
import type { Schemas } from "@/api/client";
import {
  activeFilters,
  byDay,
  cleanTagName,
  type FilterValues,
  fileNameIn,
  groupByKind,
  isEverything,
  isFiltered,
  periodDates,
  periodLabel,
  periodOf,
  tagNamed,
  toApiFilters,
  withPeriod,
} from "./model";

const txn = (id: number, occurred_on: string): Schemas["TransactionOut"] => ({
  id,
  occurred_on,
  occurred_at: null,
  amount: "-10.00",
  description: `txn ${id}`,
  account_id: 1,
  account: "Test account",
  merchant: null,
  category: null,
  category_source: null,
  payment_method: null,
  notes: null,
  tags: [],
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

// The page's controls untouched: the URL holds nothing.
const none: FilterValues = { category: "", account: "", tag: "", period: "", since: "", until: "", q: "" };
// 31 Dec 2026, 10:00 in India.
const now = new Date("2026-12-31T04:30:00Z");

describe("periodDates", () => {
  it("opens on the last 30 days: today and the 29 days before it", () => {
    expect(periodOf(none)).toBe("30d");
    expect(periodDates(none, now)).toEqual({ since: "2026-12-02", until: "2026-12-31" });
  });

  it("uses India's today, whatever the browser's zone", () => {
    // 20:00 UTC on 31 Dec is already 1 Jan in Kolkata.
    const lateEvening = new Date("2026-12-31T20:00:00Z");
    expect(periodDates(none, lateEvening)).toEqual({ since: "2026-12-03", until: "2027-01-01" });
    expect(periodDates({ ...none, period: "year" }, lateEvening).since).toBe("2027-01-01");
  });

  it("covers whole months and years", () => {
    const dates = (period: string) => periodDates({ ...none, period }, now);
    expect(dates("month")).toEqual({ since: "2026-12-01", until: "2026-12-31" });
    expect(dates("last-month")).toEqual({ since: "2026-11-01", until: "2026-11-30" });
    expect(dates("year")).toEqual({ since: "2026-01-01", until: "2026-12-31" });
    expect(dates("all")).toEqual({ since: "", until: "" });
  });

  it("treats dates in the URL as custom, as the links from Spending and Cards send them", () => {
    const linked = { ...none, since: "2026-11-16", until: "2026-12-15" };
    expect(periodOf(linked)).toBe("custom");
    expect(periodDates(linked, now)).toEqual({ since: "2026-11-16", until: "2026-12-15" });
    expect(periodOf({ ...none, period: "all", until: "2026-12-15" })).toBe("custom");
  });

  it("falls back to the default for a period it does not know", () => {
    expect(periodOf({ ...none, period: "constructor" })).toBe("30d");
  });
});

describe("withPeriod", () => {
  it("starts custom dates from the period being shown", () => {
    expect(withPeriod(none, "custom", now)).toEqual({
      period: "custom",
      since: "2026-12-02",
      until: "2026-12-31",
    });
  });

  it("drops the dates for a named period, and the default leaves the URL empty", () => {
    const custom = { ...none, period: "custom", since: "2026-11-01", until: "2026-11-05" };
    expect(withPeriod(custom, "all", now)).toEqual({ period: "all", since: "", until: "" });
    expect(withPeriod(custom, "30d", now)).toEqual({ period: "", since: "", until: "" });
  });
});

describe("periodLabel", () => {
  it("names the period, or the dates you chose", () => {
    expect(periodLabel(none)).toBe("Last 30 days");
    expect(periodLabel({ ...none, period: "all" })).toBe("All time");
    expect(periodLabel({ ...none, since: "2026-11-16", until: "2026-12-15" })).toBe(
      "16 Nov 2026 to 15 Dec 2026",
    );
    expect(periodLabel({ ...none, since: "2026-11-16" })).toBe("From 16 Nov 2026");
    expect(periodLabel({ ...none, until: "2026-12-15" })).toBe("Until 15 Dec 2026");
    expect(periodLabel({ ...none, period: "custom" })).toBe("All time"); // custom, no dates entered yet
  });
});

describe("toApiFilters", () => {
  it("sends only the period when nothing else is set", () => {
    expect(toApiFilters(none, now)).toEqual({
      uncategorised: undefined,
      category_id: undefined,
      account_id: undefined,
      untagged: undefined,
      tag_id: undefined,
      since: "2026-12-02",
      until: "2026-12-31",
      q: undefined,
    });
    expect(toApiFilters({ ...none, period: "all" }, now)).toMatchObject({
      since: undefined,
      until: undefined,
    });
  });

  it("trims the search words and drops blank ones", () => {
    expect(toApiFilters({ ...none, q: "  big basket " }).q).toBe("big basket");
    expect(toApiFilters({ ...none, q: "   " }).q).toBeUndefined();
  });

  it("turns ids into numbers", () => {
    expect(toApiFilters({ ...none, category: "7", account: "3", tag: "5" })).toMatchObject({
      category_id: 7,
      account_id: 3,
      tag_id: 5,
    });
  });

  it("asks for uncategorised or untagged transactions instead of an id", () => {
    const filters = toApiFilters({ ...none, category: "uncategorised", tag: "untagged" });
    expect([filters.uncategorised, filters.category_id]).toEqual([true, undefined]);
    expect([filters.untagged, filters.tag_id]).toEqual([true, undefined]);
  });
});

describe("isFiltered", () => {
  it("is false only for what the page opens with", () => {
    expect(isFiltered(none)).toBe(false);
    expect(isFiltered({ ...none, q: " " })).toBe(false);
    expect(isFiltered({ ...none, period: "30d" })).toBe(false);
    expect(isFiltered({ ...none, q: "tea" })).toBe(true);
    expect(isFiltered({ ...none, tag: "5" })).toBe(true);
    expect(isFiltered({ ...none, period: "all" })).toBe(true);
    expect(isFiltered({ ...none, since: "2026-11-01" })).toBe(true);
  });

  it("counts the folded controls that are set, not the search", () => {
    expect(activeFilters({ ...none, q: "tea" })).toBe(0);
    expect(activeFilters({ ...none, category: "7", tag: "untagged", period: "year" })).toBe(3);
  });

  it("knows when nothing narrows the list", () => {
    expect(isEverything({ ...none, period: "all" })).toBe(true);
    expect(isEverything(none)).toBe(false); // the last 30 days
    expect(isEverything({ ...none, period: "all", tag: "5" })).toBe(false);
  });
});

describe("tags", () => {
  it("cleans a name the way the server does", () => {
    expect(cleanTagName("  #Trip  Munnar ")).toBe("Trip-Munnar");
    expect(cleanTagName("##online")).toBe("online");
    expect(cleanTagName(" # ")).toBe("");
  });

  it("finds a tag by name whatever the case", () => {
    const tags = [
      { id: 1, name: "Online" },
      { id: 2, name: "trip" },
    ];
    expect(tagNamed(tags, "online")?.id).toBe(1);
    expect(tagNamed(tags, "trips")).toBeUndefined();
  });
});

describe("fileNameIn", () => {
  it("reads the name the server gave the export", () => {
    expect(fileNameIn('attachment; filename="arthascope-transactions-all.pdf"')).toBe(
      "arthascope-transactions-all.pdf",
    );
    expect(fileNameIn(null)).toBeUndefined();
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
