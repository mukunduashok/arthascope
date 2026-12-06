import { useSyncExternalStore } from "react";

/** Which collapsible cards the user has opened; every card starts closed and the choice is remembered. */
const STORAGE_KEY = "arthascope-open-cards";
const listeners = new Set<() => void>();

export function parseOpen(stored: string | null): ReadonlySet<string> {
  try {
    const value: unknown = JSON.parse(stored ?? "[]");
    return new Set(Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

export function toggled(open: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(open);
  if (!next.delete(id)) next.add(id);
  return next;
}

// useSyncExternalStore needs the same value until something changes, so the set is cached.
let cached: { raw: string | null; open: ReadonlySet<string> } | undefined;

function read(): ReadonlySet<string> {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (cached?.raw !== raw) cached = { raw, open: parseOpen(raw) };
  return cached.open;
}

function toggle(id: string): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify([...toggled(read(), id)]));
  for (const notify of listeners) notify();
}

export function useCardOpen(id: string): [open: boolean, toggle: () => void] {
  const open = useSyncExternalStore((notify) => {
    listeners.add(notify);
    return () => listeners.delete(notify);
  }, read);
  return [open.has(id), () => toggle(id)];
}
