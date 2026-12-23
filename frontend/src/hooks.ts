import { useEffect, useRef, useState } from "react";

/** Polls `fn` every `ms` milliseconds. Returns [data, error, refresh]. */
export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const tick = async () => {
    try { setData(await fnRef.current()); setError(null); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  useEffect(() => {
    let alive = true;
    const run = async () => { if (alive) await tick(); };
    run();
    const t = window.setInterval(run, ms);
    return () => { alive = false; window.clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ms, ...deps]);
  return [data, error, tick] as const;
}
