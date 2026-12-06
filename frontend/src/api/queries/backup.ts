import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "../client";
import { keys } from "../keys";

const REQUESTED_POLL_MS = 5_000;

/** Polls while a dump is waiting for the backup service and the worker (a minute or so). */
export const useBackupStatus = () =>
  useQuery({
    queryKey: keys.backup,
    queryFn: () => unwrap(api.GET("/api/backup/status")),
    refetchInterval: (query) => (query.state.data?.requested ? REQUESTED_POLL_MS : false),
  });

export function useRunBackup() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/backup/run")),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.backup }),
  });
}

export function useDisconnectBackup() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/backup/connection")),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.backup }),
  });
}

/** On the first-run screen: is there a fresh install that can be restored into? */
export const useRestoreStatus = () =>
  useQuery({
    queryKey: keys.restoreStatus,
    queryFn: () => unwrap(api.GET("/api/backup/restore/status")),
    retry: false,
  });

export const useRestoreBackups = (key: string | null) =>
  useQuery({
    queryKey: keys.restoreBackups(key ?? ""),
    queryFn: () => unwrap(api.GET("/api/backup/restore/backups", { params: { query: { key: key ?? "" } } })),
    enabled: key !== null,
    retry: false,
  });

export function usePrepareRestore() {
  return useMutation({
    mutationFn: (body: { session: string; backup_id: string }) =>
      unwrap(api.POST("/api/backup/restore/prepare", { body })),
  });
}
