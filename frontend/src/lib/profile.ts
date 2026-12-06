import { useSyncExternalStore } from "react";

/** Whose numbers the dashboard shows: one person's accounts, or everyone's ("all"). */
export type Profile = "all" | number;

const STORAGE_KEY = "arthascope-profile";
const listeners = new Set<() => void>();

function read(): Profile {
  const stored = localStorage.getItem(STORAGE_KEY);
  const id = Number(stored);
  return stored && Number.isInteger(id) && id > 0 ? id : "all";
}

export function setProfile(profile: Profile): void {
  localStorage.setItem(STORAGE_KEY, String(profile));
  for (const notify of listeners) notify();
}

export function useProfile(): Profile {
  return useSyncExternalStore((notify) => {
    listeners.add(notify);
    return () => listeners.delete(notify);
  }, read);
}

/** The `owner_id` to send to the API: undefined means everyone. */
export function useOwnerId(): number | undefined {
  const profile = useProfile();
  return profile === "all" ? undefined : profile;
}
