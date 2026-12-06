import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** Same origin as the UI (Vite proxies /api in development). */
export const api = createClient<paths>({ baseUrl: "" });

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

type Result<T> = { data?: T; error?: unknown; response: Response };

/** openapi-typescript drops `propertyNames`, so enum-keyed dicts arrive as `Record<string, V>`; the keys are K. */
export function entriesOf<K extends string, V>(dict: Record<string, V>): [K, V][] {
  return Object.entries(dict) as [K, V][];
}

function detail(error: unknown): string | undefined {
  if (error && typeof error === "object" && "detail" in error) {
    const d = (error as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((e) => (e as { msg?: string }).msg ?? "Invalid input").join("; ");
  }
  return undefined;
}

/** Turns an openapi-fetch result into data, or throws an ApiError with FastAPI's `detail` message. */
export async function unwrap<T>(request: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await request;
  if (!response.ok) {
    throw new ApiError(detail(error) ?? `Request failed (${response.status})`, response.status);
  }
  return data as T;
}
