import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "../client";
import { keys } from "../keys";

type Options = Record<string, unknown>;

/** Passkeys need a secure context (https or localhost) and the JSON helpers of current browsers. */
export const passkeysSupported = () =>
  typeof window !== "undefined" &&
  window.isSecureContext &&
  "PublicKeyCredential" in window &&
  "parseCreationOptionsFromJSON" in PublicKeyCredential;

export const useAuthStatus = () =>
  useQuery({ queryKey: keys.auth, queryFn: () => unwrap(api.GET("/api/auth/status")), retry: false });

/**
 * After signing in or out, nothing cached from the other state may linger. The auth query itself stays: the
 * gate is subscribed to it, and `client.clear()` would detach that subscription so the screen never updated.
 */
export function dropCachedData(client: QueryClient) {
  client.removeQueries({
    predicate: (query) => query.queryKey.length !== 1 || query.queryKey[0] !== keys.auth[0],
  });
}

function useAuthChange() {
  const client = useQueryClient();
  return (status: Schemas["AuthStatus"]) => {
    dropCachedData(client);
    client.setQueryData(keys.auth, status);
  };
}

export function useSetupPin() {
  const onSuccess = useAuthChange();
  return useMutation({
    mutationFn: (pin: string) => unwrap(api.POST("/api/auth/setup", { body: { pin } })),
    onSuccess,
  });
}

export function useLogin() {
  const onSuccess = useAuthChange();
  return useMutation({
    mutationFn: (pin: string) => unwrap(api.POST("/api/auth/login", { body: { pin } })),
    onSuccess,
  });
}

export function useLogout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/auth/logout")),
    onSuccess: async () => {
      dropCachedData(client);
      await client.invalidateQueries({ queryKey: keys.auth });
    },
  });
}

export function useChangePin() {
  return useMutation({
    mutationFn: (body: Schemas["ChangePinIn"]) => unwrap(api.POST("/api/auth/pin", { body })),
  });
}

export function useLoginWithPasskey() {
  const onSuccess = useAuthChange();
  return useMutation({
    mutationFn: async () => {
      const options = await unwrap(api.POST("/api/auth/passkeys/login-options"));
      const credential = await navigator.credentials.get({
        publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(
          options as unknown as PublicKeyCredentialRequestOptionsJSON,
        ),
      });
      if (!(credential instanceof PublicKeyCredential)) throw new Error("No passkey was provided");
      return unwrap(
        api.POST("/api/auth/passkeys/login", {
          body: { credential: credential.toJSON() as unknown as Options },
        }),
      );
    },
    onSuccess,
  });
}

export const usePasskeys = () =>
  useQuery({ queryKey: keys.passkeys, queryFn: () => unwrap(api.GET("/api/auth/passkeys")) });

export function useRegisterPasskey() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (name: string) => {
      const options = await unwrap(api.POST("/api/auth/passkeys/register-options"));
      const credential = await navigator.credentials.create({
        publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(
          options as unknown as PublicKeyCredentialCreationOptionsJSON,
        ),
      });
      if (!(credential instanceof PublicKeyCredential)) throw new Error("No passkey was created");
      return unwrap(
        api.POST("/api/auth/passkeys", {
          body: { name, credential: credential.toJSON() as unknown as Options },
        }),
      );
    },
    onSuccess: () => client.invalidateQueries({ queryKey: keys.passkeys }),
  });
}

export function useDeletePasskey() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(api.DELETE("/api/auth/passkeys/{passkey_id}", { params: { path: { passkey_id: id } } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.passkeys }),
  });
}
