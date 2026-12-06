/** Whole days from `today` to the cycle's last day, both `YYYY-MM-DD` (0 on the last day itself). */
export function daysLeft(end: string, today: string): number {
  return Math.round((Date.parse(end) - Date.parse(today)) / 86_400_000);
}

/** The transactions page filtered to one card and one billing cycle. */
export function cycleLink(accountId: number, cycle: { start: string; end: string }): string {
  return `/transactions?account=${accountId}&since=${cycle.start}&until=${cycle.end}`;
}
