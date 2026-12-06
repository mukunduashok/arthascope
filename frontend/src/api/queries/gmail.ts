import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "../client";
import { keys } from "../keys";

const STATUS_POLL_MS = 2_000;

/** Polls while a sync runs (the server says so) and, with `justStarted`, until the server reports it. */
export const useGmailStatus = (justStarted: boolean) =>
  useQuery({
    queryKey: keys.gmailStatus,
    queryFn: () => unwrap(api.GET("/api/gmail/status")),
    refetchInterval: (query) => (justStarted || query.state.data?.syncing ? STATUS_POLL_MS : false),
  });

export const usePasswords = () =>
  useQuery({ queryKey: keys.passwords, queryFn: () => unwrap(api.GET("/api/gmail/passwords")) });

export const useFailedEmails = (poll: boolean) =>
  useQuery({
    queryKey: keys.failedEmails,
    queryFn: () => unwrap(api.GET("/api/gmail/emails", { params: { query: { status: "failed" } } })),
    refetchInterval: poll ? 5_000 : false,
  });

export function useSync() {
  return useMutation({
    mutationFn: (backfillDays?: number) =>
      unwrap(api.POST("/api/gmail/sync", { params: { query: { backfill_days: backfillDays } } })),
  });
}

export function useDisconnect() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/gmail/accounts/{account_id}", { params: { path: { account_id: id } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.gmailStatus }),
  });
}

export function useUpdateSource() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ name, ...body }: Schemas["SourceUpdate"] & { name: string }) =>
      unwrap(api.PUT("/api/gmail/sources/{name}", { params: { path: { name } }, body })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.gmailStatus }),
  });
}

export function useSavePassword() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ source, ...body }: Schemas["PasswordIn"] & { source: string }) =>
      unwrap(api.PUT("/api/gmail/passwords/{source}", { params: { path: { source } }, body })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.gmail }),
  });
}

export function useDeletePassword() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/gmail/passwords/{password_id}", { params: { path: { password_id: id } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.gmail }),
  });
}

export function useRetryFailed() {
  return useMutation({
    mutationFn: (source?: string) => unwrap(api.POST("/api/gmail/emails/retry", { body: { source } })),
  });
}

export function useDismissEmail() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ accountId, gmailId }: { accountId: number; gmailId: string }) =>
      unwrap(
        api.POST("/api/gmail/emails/{account_id}/{gmail_id}/dismiss", {
          params: { path: { account_id: accountId, gmail_id: gmailId } },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.gmail }),
  });
}
