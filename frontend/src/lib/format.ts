/** Number and money display. The API sends money as decimal strings; these helpers accept both. */

type Amount = string | number | null | undefined;

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});
const rupeesPaise = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const plain = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 4 });

export function toNumber(value: Amount): number {
  const n = typeof value === "number" ? value : Number(value ?? 0);
  return Number.isFinite(n) ? n : 0;
}

/** ₹44,07,340 (Indian digit grouping). `paise` keeps two decimals. */
export function formatMoney(value: Amount, { paise = false, signed = false } = {}): string {
  const n = toNumber(value);
  const text = (paise ? rupeesPaise : rupees).format(Math.abs(n));
  if (n < 0) return `−${text}`;
  return signed && n > 0 ? `+${text}` : text;
}

/** ₹44.07L, ₹1.25Cr, ₹8.5K — for cards and chart axes. */
export function formatCompact(value: Amount): string {
  const n = toNumber(value);
  const abs = Math.abs(n);
  const sign = n < 0 ? "−" : "";
  const scaled = (divisor: number, digits: number, unit: string) =>
    `${sign}₹${(abs / divisor).toFixed(digits).replace(/\.?0+$/, "")}${unit}`;
  if (abs >= 1e7) return scaled(1e7, 2, "Cr");
  if (abs >= 1e5) return scaled(1e5, 2, "L");
  if (abs >= 1e3) return scaled(1e3, 1, "K");
  return `${sign}₹${Math.round(abs)}`;
}

export function formatNumber(value: Amount): string {
  return plain.format(toNumber(value));
}

export function formatPercent(value: number, digits = 1): string {
  return `${value.toFixed(digits)}%`;
}
