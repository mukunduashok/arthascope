import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "../client";
import { invalidate, keys } from "../keys";

export const useAccounts = () =>
  useQuery({
    queryKey: keys.accounts,
    queryFn: () => unwrap(api.GET("/api/accounts")),
    staleTime: 5 * 60_000,
  });

export const usePeople = () =>
  useQuery({ queryKey: keys.people, queryFn: () => unwrap(api.GET("/api/people")) });

/** Owners and merges change net worth splits and account lists everywhere. */
function useInvalidateAccounts() {
  const client = useQueryClient();
  return () =>
    invalidate(client, [
      keys.accounts,
      keys.people,
      keys.networth,
      keys.overview,
      keys.spending,
      keys.categories,
      keys.gmailStatus,
      keys.transactions,
      keys.cards,
    ]);
}

export function useUpdatePerson() {
  const onSuccess = useInvalidateAccounts();
  return useMutation({
    mutationFn: ({ id, ...body }: Schemas["PersonUpdate"] & { id: number }) =>
      unwrap(api.PATCH("/api/people/{person_id}", { params: { path: { person_id: id } }, body })),
    onSuccess,
  });
}

/** Owner, nickname and statement day: only the fields given change. */
export function useUpdateAccount() {
  const onSuccess = useInvalidateAccounts();
  return useMutation({
    mutationFn: ({ id, ...body }: Schemas["AccountUpdate"] & { id: number }) =>
      unwrap(api.PATCH("/api/accounts/{account_id}", { params: { path: { account_id: id } }, body })),
    onSuccess,
  });
}

export function useSetDebitCardNickname() {
  const onSuccess = useInvalidateAccounts();
  return useMutation({
    mutationFn: ({ id, suffix, nickname }: { id: number; suffix: string; nickname: string | null }) =>
      unwrap(
        api.PUT("/api/accounts/{account_id}/debit-cards/{suffix}", {
          params: { path: { account_id: id, suffix } },
          body: { nickname },
        }),
      ),
    onSuccess,
  });
}

export function useMergeAccount() {
  const onSuccess = useInvalidateAccounts();
  return useMutation({
    mutationFn: ({ id, targetId }: { id: number; targetId: number }) =>
      unwrap(
        api.POST("/api/accounts/{account_id}/merge-into/{target_id}", {
          params: { path: { account_id: id, target_id: targetId } },
        }),
      ),
    onSuccess,
  });
}

/** A mailbox's owner is assigned to the accounts found through it, so it lives with the accounts. */
export function useSetMailboxOwner() {
  const onSuccess = useInvalidateAccounts();
  return useMutation({
    mutationFn: ({ id, ownerId }: { id: number; ownerId: number | null }) =>
      unwrap(
        api.PUT("/api/gmail/accounts/{account_id}/owner", {
          params: { path: { account_id: id } },
          body: { owner_id: ownerId },
        }),
      ),
    onSuccess,
  });
}
