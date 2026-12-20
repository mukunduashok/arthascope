import type { Schemas } from "@/api/client";
import { toNumber } from "@/lib/format";

type Entry = Schemas["RecurringOut"];
export type Frequency = Entry["frequency"];

export const FREQUENCIES: [Frequency, string][] = [
  ["weekly", "Weekly"],
  ["monthly", "Monthly"],
  ["quarterly", "Quarterly"],
  ["half_yearly", "Twice a year"],
  ["yearly", "Yearly"],
];

export const frequencyLabel = (f: Frequency) => FREQUENCIES.find(([value]) => value === f)?.[1] ?? f;

export function dueIn(days: number): string {
  if (days < 0) return `Overdue by ${-days} ${days === -1 ? "day" : "days"}`;
  if (days === 0) return "Due today";
  if (days === 1) return "Due tomorrow";
  return `Due in ${days} days`;
}

/** Overdue in red, due within 3 days highlighted. */
export function dueClass(days: number): string {
  if (days < 0) return "text-xs font-medium text-neg";
  return days <= 3 ? "text-xs font-medium text-accent" : "text-xs text-muted";
}

/** The due date one period after `paidOn` (ISO dates); a month too short keeps its last day (31 Jan → 28 Feb). */
export function nextDueAfter(paidOn: string, frequency: Frequency): string {
  const paid = new Date(`${paidOn}T00:00:00Z`);
  const [y, m, d] = [paid.getUTCFullYear(), paid.getUTCMonth(), paid.getUTCDate()];
  const iso = (date: number) => new Date(date).toISOString().slice(0, 10);
  if (frequency === "weekly") return iso(Date.UTC(y, m, d + 7));
  const months = { monthly: 1, quarterly: 3, half_yearly: 6, yearly: 12 }[frequency];
  const lastDay = new Date(Date.UTC(y, m + months + 1, 0)).getUTCDate();
  return iso(Date.UTC(y, m + months, Math.min(d, lastDay)));
}

/** What the entry form edits: the amount without a sign, and whether it is paid or received. */
export type EntryForm = {
  name: string;
  direction: "payment" | "income";
  amount: string;
  frequency: Frequency;
  due_on: string;
  /** A category id, or "" for none. */
  category_id: string;
};

type EntryLike = {
  name: string;
  amount: string;
  frequency: Frequency;
  due_on: string;
  category_id?: number | null;
};

export function formFrom(entry: EntryLike): EntryForm {
  const n = toNumber(entry.amount);
  return {
    name: entry.name,
    direction: n > 0 ? "income" : "payment",
    amount: String(Math.abs(n)),
    frequency: entry.frequency,
    due_on: entry.due_on,
    category_id: entry.category_id == null ? "" : String(entry.category_id),
  };
}

/** The request body, or a message saying what is missing. */
export function toBody(form: EntryForm): Schemas["RecurringIn"] | string {
  const name = form.name.trim();
  const amount = Number(form.amount);
  if (!name) return "Enter who it is paid to or received from";
  if (!form.amount.trim() || !Number.isFinite(amount) || amount <= 0) return "Enter an amount above zero";
  if (!form.due_on) return "Pick a due date";
  const value = form.amount.trim().replace(/^\+/, "");
  return {
    name,
    amount: form.direction === "payment" ? `-${value}` : value,
    frequency: form.frequency,
    due_on: form.due_on,
    category_id: form.category_id ? Number(form.category_id) : null,
  };
}
