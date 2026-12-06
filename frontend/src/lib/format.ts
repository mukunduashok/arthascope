/** Display formatting. The API sends money as decimal strings; these helpers accept both. */
import type { Schemas } from "@/api/client";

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

const DECIMAL = /^([+-]?)(\d+)(?:\.(\d+))?$/;

/** A decimal string as an integer count of 10^-scale units. */
function parseDecimal(value: string): { units: bigint; scale: number } {
  const match = DECIMAL.exec(value.trim());
  if (!match) throw new RangeError(`Not a decimal amount: "${value}"`);
  const [, sign, whole = "0", fraction = ""] = match;
  const units = BigInt(whole + fraction);
  return { units: sign === "-" ? -units : units, scale: fraction.length };
}

function formatDecimal(units: bigint, scale: number): string {
  const digits = (units < 0n ? -units : units).toString().padStart(scale + 1, "0");
  const whole = digits.slice(0, digits.length - scale);
  const text = scale === 0 ? whole : `${whole}.${digits.slice(digits.length - scale)}`;
  return units < 0n ? `-${text}` : text;
}

/** Exact sum of decimal strings (no floating point), as a decimal string. */
export function sumDecimals(values: string[]): string {
  const parsed = values.map(parseDecimal);
  const scale = Math.max(0, ...parsed.map((p) => p.scale));
  const total = parsed.reduce((sum, p) => sum + p.units * 10n ** BigInt(scale - p.scale), 0n);
  return formatDecimal(total, scale);
}

/** Exact `a - b` of decimal strings. */
export function subtractDecimals(a: string, b: string): string {
  const { units, scale } = parseDecimal(b);
  const negated = formatDecimal(-units, scale);
  return sumDecimals([a, negated]);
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

// One table per API enum, keyed by the generated union: adding a value on the backend fails the type
// check here until it has a label. Values shared between enums (cash, gold, other…) read the same.
const ACCOUNT_KIND: Record<Schemas["AccountKind"], string> = {
  savings: "Savings",
  current: "Current",
  credit_card: "Credit cards",
  wallet: "Wallet",
  cash: "Cash",
  loan: "Loan",
  demat: "Demat",
  mf_folio: "Mutual funds",
  nps: "NPS",
  epf: "EPF",
  ppf: "PPF",
  fixed_deposit: "Fixed deposits",
  recurring_deposit: "Recurring deposits",
  bond_platform: "Bond platforms",
  insurance: "Insurance",
  property: "Property",
  gold: "Gold",
  other: "Other",
};

const HOLDING_TYPE: Record<Schemas["HoldingType"], string> = {
  mutual_funds: "Mutual funds",
  stocks: "Stocks",
  etfs: "ETFs",
  bonds: "Bonds",
  gold: "Gold",
  reits_invits: "REITs & InvITs",
  nps: "NPS",
  deposits: "Deposits",
  provident_funds: "Provident funds",
  insurance: "Insurance",
  property: "Property",
  crypto: "Crypto",
  bank_accounts: "Bank accounts",
  prepaid_cards_wallets: "Prepaid cards & wallets",
  cash: "Cash",
  other: "Other",
};

const ASSET_CLASS: Record<Schemas["AssetClass"], string> = {
  equity: "Equity",
  debt: "Debt",
  hybrid: "Hybrid",
  gold: "Gold",
  real_estate: "Real estate",
  cash: "Cash",
  alternative: "Alternative",
  other: "Other",
};

const CATEGORY_KIND: Record<Schemas["CategoryKind"], string> = {
  expense: "Expense",
  income: "Income",
  transfer: "Transfer",
  investment: "Investment",
};

const PAYMENT_METHOD: Record<Schemas["PaymentMethod"], string> = {
  upi: "UPI",
  card: "Card",
  netbanking: "Netbanking",
  neft: "NEFT",
  imps: "IMPS",
  rtgs: "RTGS",
  nach: "NACH",
  atm: "ATM",
  cash: "Cash",
  cheque: "Cheque",
  wallet: "Wallet",
  other: "Other",
};

const EMAIL_STATUS: Record<Schemas["EmailStatus"], string> = {
  parsed: "Parsed",
  failed: "Failed",
  pending: "Pending",
  needs_password: "Needs password",
  ignored: "Ignored",
  unverified: "Sender not verified",
};

const GMAIL_ACCOUNT_STATUS: Record<Schemas["GmailAccountStatus"], string> = {
  active: "Active",
  needs_reconnect: "Needs reconnect",
};

const LEFT_OUT: Record<keyof Schemas["LeftOut"], string> = {
  own_transfers: "Between your accounts",
  card_payments: "Credit card bills paid",
  sent_to_others: "Sent to others",
  received_from_others: "Received from others",
  invested_net: "Invested (net)",
};

// Email sources are rows in the database, not an enum: new ones show up with a generic label.
const SOURCE: Record<string, string> = {
  cams_cas: "CAMS CAS",
  cdsl_cas: "CDSL CAS",
  nsdl_cas: "NSDL CAS",
  wint_wealth: "Wint Wealth",
};

const LABELS: Record<string, string> = {
  ...SOURCE,
  ...ACCOUNT_KIND,
  ...HOLDING_TYPE,
  ...ASSET_CLASS,
  ...CATEGORY_KIND,
  ...PAYMENT_METHOD,
  ...EMAIL_STATUS,
  ...GMAIL_ACCOUNT_STATUS,
  ...LEFT_OUT,
};

/** "mf_folio" → "Mutual funds"; unknown keys (new sources, import stats) are title-cased. */
export function label(key: string): string {
  return LABELS[key] ?? key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}
