import { useSyncExternalStore } from "react";

/** Amounts stay hidden until the user reveals them, and hide again by themselves after this long. */
export const REVEAL_MS = 5 * 60_000;

// Deliberately in memory only: a reload or a new tab starts hidden again.
let hidden = true;
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();

function set(next: boolean): void {
  hidden = next;
  clearTimeout(timer);
  timer = next ? undefined : setTimeout(() => set(true), REVEAL_MS);
  for (const notify of listeners) notify();
}

export function areAmountsHidden(): boolean {
  return hidden;
}

export function toggleAmountsHidden(): void {
  set(!hidden);
}

export function useAmountsHidden(): boolean {
  return useSyncExternalStore((notify) => {
    listeners.add(notify);
    return () => listeners.delete(notify);
  }, areAmountsHidden);
}
