// Runs work once the browser is idle after load, so it stays out of the hydration long task.
export function whenIdle(work: () => void): () => void {
  let cancelled = false;
  let handle: number | undefined;
  const schedule = () => {
    if (cancelled) return;
    if (typeof window.requestIdleCallback === "function") handle = window.requestIdleCallback(() => !cancelled && work(), { timeout: 2000 });
    else handle = setTimeout(() => !cancelled && work(), 200) as unknown as number;
  };
  if (document.readyState === "complete") schedule();
  else window.addEventListener("load", schedule, { once: true });
  return () => {
    cancelled = true;
    window.removeEventListener("load", schedule);
    if (handle !== undefined) {
      if (typeof window.cancelIdleCallback === "function") window.cancelIdleCallback(handle);
      clearTimeout(handle);
    }
  };
}
