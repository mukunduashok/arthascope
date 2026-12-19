import { describe, expect, it } from "vitest";
import { subtractDecimals, sumDecimals } from "./decimal";

describe("exact decimals", () => {
  it("sums without floating point drift", () => {
    expect(0.1 + 0.2).not.toBe(0.3);
    expect(sumDecimals(["0.10", "0.20"])).toBe("0.30");
    expect(sumDecimals(["1234567890123456.78", "0.01"])).toBe("1234567890123456.79");
  });

  it("mixes scales and signs", () => {
    expect(sumDecimals(["100", "-0.5", "-99.75"])).toBe("-0.25");
    expect(sumDecimals(["-0.30", "0.30"])).toBe("0.00");
    expect(sumDecimals([])).toBe("0");
  });

  it("subtracts", () => {
    expect(subtractDecimals("4407339.97", "4400000.00")).toBe("7339.97");
    expect(subtractDecimals("1.5", "2")).toBe("-0.5");
  });

  it("rejects text that is not a decimal", () => {
    expect(() => sumDecimals(["1e3"])).toThrow(RangeError);
  });
});
