/** Display names for API enum values and other keys. */
import type { Schemas } from "@/api/client";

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
  amazon_pay: "Amazon Pay",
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
