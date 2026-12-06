import { useCallback, useEffect, useRef, useState } from "react";

/** `active` is true for `durationMs` after `start()`; restarting extends the window. */
export function usePollingWindow(durationMs: number) {
  const [active, setActive] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  const start = useCallback(() => {
    clearTimeout(timer.current);
    setActive(true);
    timer.current = setTimeout(() => setActive(false), durationMs);
  }, [durationMs]);

  useEffect(() => () => clearTimeout(timer.current), []);

  return { active, start };
}
