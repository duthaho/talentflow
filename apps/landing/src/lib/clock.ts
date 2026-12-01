type Timer = { remaining: number; started: number; handle?: ReturnType<typeof setTimeout>; resolve: () => void };

// A clock whose waits only count playing time, so a paused animation does not change at all (WCAG 2.2.2).
export function createClock() {
  const timers = new Set<Timer>();
  let playing = false;

  const start = (timer: Timer) => {
    timer.started = Date.now();
    timer.handle = setTimeout(() => {
      timers.delete(timer);
      timer.resolve();
    }, timer.remaining);
  };

  return {
    wait(ms: number): Promise<void> {
      return new Promise((resolve) => {
        const timer: Timer = { remaining: ms, started: 0, resolve };
        timers.add(timer);
        if (playing) start(timer);
      });
    },
    setPlaying(next: boolean) {
      if (next === playing) return;
      playing = next;
      for (const timer of timers) {
        if (playing) start(timer);
        else {
          clearTimeout(timer.handle);
          timer.remaining = Math.max(0, timer.remaining - (Date.now() - timer.started));
        }
      }
    },
    stop() {
      for (const timer of timers) clearTimeout(timer.handle);
      timers.clear();
      playing = false;
    },
  };
}
