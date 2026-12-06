import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, type Schemas } from "../client";
import { invalidate, keys } from "../keys";

/** Multipart uploads (openapi-fetch's JSON typing doesn't fit files). */
async function upload<T>(url: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(url, { method: "POST", body: form });
  const body = await response.json().catch(() => undefined);
  if (!response.ok) {
    const message = typeof body?.detail === "string" ? body.detail : `Upload failed (${response.status})`;
    throw new ApiError(message, response.status);
  }
  return body as T;
}

/** What a statement or broker file can change: holdings, accounts they create, and their transactions. */
const holdingsDependents = [
  keys.networth,
  keys.overview,
  keys.accounts,
  keys.transactions,
  keys.spending,
  keys.categories,
];

export function useImportStatement() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ source, file }: { source: string; file: File }) =>
      upload<{ status: string }>(`/api/imports/${encodeURIComponent(source)}`, file),
    onSuccess: () => invalidate(client, holdingsDependents),
  });
}

export function useImportGroww() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, expect }: { file: File; expect: Schemas["FileKind"] }) =>
      upload<Schemas["Report"]>(`/api/imports/broker/groww?expect=${expect}`, file),
    onSuccess: () => invalidate(client, holdingsDependents),
  });
}

export function useImportFincoach() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => upload<Record<string, number>>("/api/categories/import-fincoach", file),
    onSuccess: () => invalidate(client, [keys.transactions, keys.spending, keys.categories, keys.overview]),
  });
}
