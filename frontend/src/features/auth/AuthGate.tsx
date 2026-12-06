import type { ReactNode } from "react";
import { useAuthStatus } from "@/api/queries/auth";
import { Skeleton } from "@/components/ui/Skeleton";
import { SignIn } from "./SignIn";

/** Shows the app only to a signed-in owner; the API enforces the same, this just avoids a wall of 401s. */
export function AuthGate({ children }: { children: ReactNode }) {
  const status = useAuthStatus();
  if (status.isPending) return <Skeleton className="m-6 h-40" />;
  if (status.isError) {
    return <p className="p-6 text-sm text-neg">Could not reach the server: {status.error.message}</p>;
  }
  const { setup_required, signed_in, has_passkeys } = status.data;
  if (!signed_in) return <SignIn setup={setup_required} hasPasskeys={has_passkeys} />;
  return children;
}
