import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { expect, test } from "vitest";
import { keys } from "../keys";
import { dropCachedData } from "./auth";

test("dropping cached data keeps the auth query that the sign-in gate is watching", async () => {
  const client = new QueryClient();
  const seen: unknown[] = [];
  const observer = new QueryObserver(client, { queryKey: keys.auth, queryFn: () => "signed out" });
  const stop = observer.subscribe((result) => seen.push(result.data));
  await observer.refetch();
  client.setQueryData(["accounts"], [1]);

  dropCachedData(client);
  client.setQueryData(keys.auth, "signed in");

  expect(client.getQueryData(["accounts"])).toBeUndefined();
  expect(observer.getCurrentResult().data).toBe("signed in");
  stop();
});
