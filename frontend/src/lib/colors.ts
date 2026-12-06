import type { Schemas } from "@/api/client";

/** Stable colours so an asset class or category looks the same on every chart. */
const ASSET_CLASS: Record<Schemas["AssetClass"], string> = {
  equity: "#6366f1",
  debt: "#0ea5e9",
  cash: "#10b981",
  gold: "#f59e0b",
  hybrid: "#a855f7",
  real_estate: "#f43f5e",
  alternative: "#14b8a6",
  other: "#94a3b8",
};

const PALETTE = [
  "#6366f1",
  "#0ea5e9",
  "#10b981",
  "#f59e0b",
  "#a855f7",
  "#f43f5e",
  "#14b8a6",
  "#ec4899",
  "#84cc16",
  "#f97316",
];

const HOLDING_TYPE: Record<Schemas["HoldingType"], string> = {
  bank_accounts: "#10b981",
  prepaid_cards_wallets: "#84cc16",
  mutual_funds: "#6366f1",
  stocks: "#a855f7",
  etfs: "#ec4899",
  bonds: "#0ea5e9",
  nps: "#f97316",
  gold: "#f59e0b",
  reits_invits: "#14b8a6",
  deposits: "#06b6d4",
  provident_funds: "#f43f5e",
  insurance: "#94a3b8",
  property: "#94a3b8",
  crypto: "#94a3b8",
  cash: "#94a3b8",
  other: "#94a3b8",
};

export const holdingTypeColor = (key: Schemas["HoldingType"]): string => HOLDING_TYPE[key];

export const assetClassColor = (key: Schemas["AssetClass"]): string => ASSET_CLASS[key];

export function paletteColor(index: number): string {
  return PALETTE[index % PALETTE.length] ?? "#94a3b8";
}
