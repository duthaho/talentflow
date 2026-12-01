import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createClock } from "./clock";

describe("pausable clock", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("counts only playing time", async () => {
    const clock = createClock();
    const done = vi.fn();
    clock.wait(1000).then(done);
    clock.setPlaying(true);
    await vi.advanceTimersByTimeAsync(600);
    clock.setPlaying(false);
    await vi.advanceTimersByTimeAsync(5000);
    expect(done).not.toHaveBeenCalled();
    clock.setPlaying(true);
    await vi.advanceTimersByTimeAsync(399);
    expect(done).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(done).toHaveBeenCalledOnce();
  });

  it("never resolves after stop", async () => {
    const clock = createClock();
    const done = vi.fn();
    clock.setPlaying(true);
    clock.wait(10).then(done);
    clock.stop();
    await vi.advanceTimersByTimeAsync(100);
    expect(done).not.toHaveBeenCalled();
  });
});
