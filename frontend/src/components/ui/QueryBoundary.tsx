import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Skeleton } from "./Skeleton";
import { ErrorState } from "./States";

type Props<T> = {
  query: UseQueryResult<T>;
  /** Size of the placeholder while loading, e.g. "h-40". */
  skeleton?: string;
  children: (data: T) => ReactNode;
};

/** A skeleton while the query loads, an error with a retry button if it failed, else `children(data)`. */
export function QueryBoundary<T>({ query, skeleton = "h-40", children }: Props<T>) {
  if (query.isError) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (query.data === undefined) return <Skeleton className={skeleton} />;
  return children(query.data);
}
