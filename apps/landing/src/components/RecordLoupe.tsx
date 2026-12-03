"use client";

import { useEffect, useRef } from "react";

import { whenIdle } from "@/lib/idle";
import { prefersReducedMotion } from "@/lib/motion";
import { messages as m } from "@/messages";

import { Shot } from "./Shot";

// Audit timeline entries in the captured candidate screen, as fractions of the 1184 × 760 crop.
const ENTRIES = [342 / 760, 414 / 760, 466 / 760, 518 / 760];
const ENTRY_X = 854 / 1184;
const ZOOM = 2.2;

export function RecordLoupe() {
  const visual = useRef<HTMLElement>(null);
  const lens = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const figure = visual.current;
    const loupe = lens.current;
    if (!figure || !loupe) return;
    let queued = false;
    const place = () => {
      queued = false;
      const sheet = figure.querySelector<HTMLElement>(".sheet--record");
      if (!sheet) return;
      const r = figure.getBoundingClientRect();
      const vh = window.innerHeight;
      const p = prefersReducedMotion() ? 0 : Math.min(1, Math.max(0, (vh * 0.8 - r.top) / (r.height + vh * 0.3)));
      const w = sheet.clientWidth - 20;
      const h = (w * 760) / 1184;
      const y = ENTRIES[0] + p * (ENTRIES[ENTRIES.length - 1] - ENTRIES[0]);
      const size = loupe.offsetWidth;
      const cx = 10 + ENTRY_X * w;
      const cy = 10 + y * h;
      loupe.style.setProperty("--lx", `${cx - size / 2}px`);
      loupe.style.setProperty("--ly", `${cy - size / 2}px`);
      loupe.style.setProperty("--lw", `${w * ZOOM}px`);
      loupe.style.setProperty("--ix", `${size / 2 - ENTRY_X * w * ZOOM}px`);
      loupe.style.setProperty("--iy", `${size / 2 - y * h * ZOOM}px`);
    };
    const onScroll = () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(place);
    };
    const cancelStart = whenIdle(place);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      cancelStart();
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  return (
    <div className="record">
      <div className="record__copy">
        <h3 className="record__title">{m.inside.recordTitle}</h3>
        <p>{m.inside.recordBody}</p>
      </div>
      <figure ref={visual} className="record__visual" role="img" aria-label={m.inside.recordLabel}>
        <div className="sheet sheet--record">
          <Shot name="candidate" alt="" sizes="(min-width: 1000px) 55vw, 100vw" />
        </div>
        <div ref={lens} className="record__loupe" aria-hidden="true">
          <Shot name="candidate" alt="" sizes="(min-width: 1000px) 120vw, 220vw" />
        </div>
      </figure>
    </div>
  );
}
