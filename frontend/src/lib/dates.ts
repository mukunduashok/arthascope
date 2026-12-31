/** Date display and arithmetic. API dates are `YYYY-MM-DD`; "today" is India time, like the backend. */

const dayFormat = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" });
const monthFormat = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" });
const shortMonthFormat = new Intl.DateTimeFormat("en-IN", { month: "short", year: "2-digit" });

/** Dates from the API are plain `YYYY-MM-DD`; parse as local dates so they never shift a day. */
function parseDay(iso: string): Date {
  const [y = 0, m = 1, d = 1] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function formatDate(iso: string): string {
  return dayFormat.format(parseDay(iso));
}

const timeFormat = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
});

/** "2026-11-05T14:00:00+00:00" → "7:30 pm": the time of day in India, whatever the browser's zone. */
export function formatTime(iso: string): string {
  return timeFormat.format(new Date(iso));
}

/** "2026-11" → "November 2026" (or "Nov 26" when short). */
export function formatMonth(month: string, short = false): string {
  return (short ? shortMonthFormat : monthFormat).format(parseDay(`${month}-01`));
}

function isoDay(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// The backend's "today" is India time, whatever the browser's time zone is.
const kolkataParts = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Kolkata",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

function kolkataToday(now: Date): { year: number; month: number; day: number } {
  const parts = kolkataParts.formatToParts(now);
  const part = (type: string) => Number(parts.find((p) => p.type === type)?.value);
  return { year: part("year"), month: part("month"), day: part("day") };
}

export function currentMonth(now = new Date()): string {
  const { year, month } = kolkataToday(now);
  return `${year}-${String(month).padStart(2, "0")}`;
}

export function shiftMonth(month: string, by: number): string {
  const d = parseDay(`${month}-01`);
  return isoDay(new Date(d.getFullYear(), d.getMonth() + by, 1)).slice(0, 7);
}

/** First and last day of a month, for date-range filters. */
export function monthRange(month: string): { since: string; until: string } {
  const start = parseDay(`${month}-01`);
  return { since: isoDay(start), until: isoDay(new Date(start.getFullYear(), start.getMonth() + 1, 0)) };
}

export function daysAgo(days: number, now = new Date()): string {
  const { year, month, day } = kolkataToday(now);
  return new Date(Date.UTC(year, month - 1, day - days)).toISOString().slice(0, 10);
}

/** "2026-11-30T10:00:00+00:00" → "2 h ago". */
export function formatRelative(iso: string, now = Date.now()): string {
  const minutes = Math.round((now - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}
