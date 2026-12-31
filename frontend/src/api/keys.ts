import type { QueryClient, QueryKey } from "@tanstack/react-query";

export type TransactionFilters = {
  uncategorised?: boolean;
  category_id?: number;
  account_id?: number;
  owner_id?: number;
  since?: string;
  until?: string;
  tag_id?: number;
  untagged?: boolean;
  q?: string;
  limit?: number;
};

/** Cache keys for every query; hooks live in `queries/<feature>.ts`. */
export const keys = {
  networth: ["networth"] as const,
  networthOf: (owner?: number) => ["networth", "total", owner ?? "all"] as const,
  history: (since: string | undefined, owner?: number) =>
    ["networth", "history", since ?? "all", owner ?? "all"] as const,
  overview: ["overview"] as const,
  overviewOf: (owner?: number) => ["overview", owner ?? "all"] as const,
  spending: ["spending"] as const,
  summary: (month: string, owner?: number) => ["spending", "summary", month, owner ?? "all"] as const,
  trend: (months: number, owner?: number) => ["spending", "trend", months, owner ?? "all"] as const,
  insight: (owner?: number) => ["spending", "insight", owner ?? "all"] as const,
  recurring: ["recurring"] as const,
  transactions: ["transactions"] as const,
  transactionList: (filters: TransactionFilters) => ["transactions", filters] as const,
  transactionSummary: (filters: TransactionFilters) => ["transaction-summary", filters] as const,
  transactionSummaries: ["transaction-summary"] as const,
  categories: ["categories"] as const,
  cards: ["cards"] as const,
  categoriesOf: (owner?: number) => ["categories", owner ?? "all"] as const,
  tags: ["tags"] as const,
  tagsOf: (owner?: number) => ["tags", owner ?? "all"] as const,
  accounts: ["accounts"] as const,
  gmail: ["gmail"] as const,
  gmailStatus: ["gmail", "status"] as const,
  passwords: ["gmail", "passwords"] as const,
  failedEmails: ["gmail", "emails", "failed"] as const,
  people: ["people"] as const,
  backup: ["backup"] as const,
  restoreStatus: ["backup", "restore", "status"] as const,
  restoreBackups: (key: string) => ["backup", "restore", "backups", key] as const,
  auth: ["auth"] as const,
  passkeys: ["auth", "passkeys"] as const,
};

export function invalidate(client: QueryClient, queryKeys: readonly QueryKey[]): Promise<unknown> {
  return Promise.all(queryKeys.map((queryKey) => client.invalidateQueries({ queryKey })));
}
