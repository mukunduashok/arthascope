import { describe, expect, it } from "vitest";
import { parseOpen, toggled } from "./openCards";

describe("open cards", () => {
  it("starts with every card closed, even when the stored value is missing or damaged", () => {
    expect(parseOpen(null).size).toBe(0);
    expect(parseOpen("not json").size).toBe(0);
    expect(parseOpen('{"a":1}').size).toBe(0);
  });

  it("keeps only the ids that are strings", () => {
    expect([...parseOpen('["gmail", 3, "backup"]')]).toEqual(["gmail", "backup"]);
  });

  it("toggling opens a closed card and closes an open one without touching the others", () => {
    const open = toggled(new Set(["gmail"]), "backup");
    expect([...open]).toEqual(["gmail", "backup"]);
    expect([...toggled(open, "gmail")]).toEqual(["backup"]);
  });
});
