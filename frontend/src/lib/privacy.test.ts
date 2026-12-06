import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { areAmountsHidden, REVEAL_MS, toggleAmountsHidden } from "./privacy";

describe("amount privacy", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    if (!areAmountsHidden()) toggleAmountsHidden();
    vi.useRealTimers();
  });

  it("starts hidden and hides again by itself after the reveal window", () => {
    expect(areAmountsHidden()).toBe(true);
    toggleAmountsHidden();
    expect(areAmountsHidden()).toBe(false);
    vi.advanceTimersByTime(REVEAL_MS - 1);
    expect(areAmountsHidden()).toBe(false);
    vi.advanceTimersByTime(1);
    expect(areAmountsHidden()).toBe(true);
  });

  it("a manual hide cancels the pending timer, so a later reveal gets its full window", () => {
    toggleAmountsHidden();
    vi.advanceTimersByTime(REVEAL_MS - 1000);
    toggleAmountsHidden();
    toggleAmountsHidden();
    vi.advanceTimersByTime(REVEAL_MS - 1);
    expect(areAmountsHidden()).toBe(false);
  });
});
