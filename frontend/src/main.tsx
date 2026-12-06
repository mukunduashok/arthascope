import "./index.css";
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { toast } from "sonner";
import { App } from "./App";
import { ApiError } from "./api/client";
import { keys } from "./api/keys";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 60_000, retry: 1, refetchOnWindowFocus: true },
  },
  // A 401 on any request means the login ended (idle timeout, PIN changed elsewhere): re-check, which shows sign-in.
  queryCache: new QueryCache({ onError: onUnauthorized }),
  // Every failed save is reported here; a mutation's own onError only adds to this (e.g. a rollback).
  mutationCache: new MutationCache({
    onError: (error) => {
      toast.error(error.message);
      onUnauthorized(error);
    },
  }),
});

function onUnauthorized(error: Error) {
  if (error instanceof ApiError && error.status === 401) {
    void queryClient.invalidateQueries({ queryKey: keys.auth });
  }
}

const root = document.getElementById("root");
if (!root) throw new Error("#root missing from index.html");

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);

if (import.meta.env.PROD && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {
    // Not fatal: the app works without offline support (e.g. plain HTTP on a LAN address).
  });
}
