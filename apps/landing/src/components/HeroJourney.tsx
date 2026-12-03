"use client";

import { useEffect, useRef, useState } from "react";

import screens from "@/content/screens.json";
import { createClock } from "@/lib/clock";
import { whenIdle } from "@/lib/idle";
import { useReducedMotion } from "@/lib/motion";
import { messages as m } from "@/messages";

import { Shot } from "./Shot";

type Slot = (typeof screens.journey.slots)[keyof typeof screens.journey.slots];
type LogLine = { time: string; text: string };

const STAGES = ["applied", "screening", "interviewing", "offer_pending_approval", "offer_approved"] as const;
const CARD = screens.journey.card;
const FINAL_LOG: LogLine[] = [m.hero.hired, ...[...m.hero.journey].reverse()].slice(0, 3);

function placement(slot: Slot): { x: number; y: number; held: boolean } {
  const fits = slot.end + CARD.h <= slot.bottom;
  return { x: slot.x, y: fits ? slot.end : slot.top + 0.04, held: !fits };
}

export function HeroJourney() {
  const card = useRef<HTMLDivElement>(null);
  const desk = useRef<HTMLDivElement>(null);
  const [log, setLog] = useState<LogLine[]>([]);
  const [sealed, setSealed] = useState(false);
  const [pressing, setPressing] = useState(false);
  const [paused, setPaused] = useState(false);
  const reduced = useReducedMotion();
  const pausedRef = useRef(false);
  const clockRef = useRef<ReturnType<typeof createClock> | null>(null);
  const animation = useRef<Animation | null>(null);
  const visible = useRef(true);

  useEffect(() => {
    const el = card.current;
    if (!el) return;
    const place = (stage: (typeof STAGES)[number], animate: boolean) => {
      const before = el.getBoundingClientRect();
      const p = placement(screens.journey.slots[stage]);
      el.style.setProperty("--x", String(p.x));
      el.style.setProperty("--y", String(p.y));
      el.style.setProperty("--w", String(CARD.w));
      el.classList.toggle("is-held", p.held);
      el.dataset.stage = stage;
      el.dataset.ready = "true";
      if (!animate) return;
      const after = el.getBoundingClientRect();
      animation.current = el.animate(
        [
          { translate: `${before.left - after.left}px ${before.top - after.top}px`, scale: "1" },
          { translate: `${(before.left - after.left) / 2}px ${(before.top - after.top) / 2 - 18}px`, scale: "1.06" },
          { translate: "0 0", scale: "1" },
        ],
        { duration: 900, easing: "cubic-bezier(.3,.7,.2,1)" },
      );
      if (pausedRef.current || !visible.current) animation.current.pause();
    };

    if (reduced) {
      place("offer_approved", false);
      return;
    }

    const clock = createClock();
    clockRef.current = clock;
    let alive = true;
    const sync = () => clock.setPlaying(!pausedRef.current && visible.current);
    const observer = new IntersectionObserver(([entry]) => {
      visible.current = entry.isIntersecting;
      sync();
      if (!visible.current) animation.current?.pause();
      else if (!pausedRef.current) animation.current?.play();
    });
    if (desk.current) observer.observe(desk.current);

    const run = async () => {
      while (alive) {
        place("applied", false);
        await clock.wait(700);
        for (const [i, step] of m.hero.journey.entries()) {
          if (!alive) return;
          setLog((lines) => [{ time: step.time, text: step.text }, ...lines].slice(0, 3));
          place(STAGES[i + 1], true);
          await clock.wait(1500);
        }
        if (!alive) return;
        setLog((lines) => [m.hero.hired, ...lines].slice(0, 3));
        setSealed(true);
        setPressing(true);
        await clock.wait(3600);
        setSealed(false);
        setPressing(false);
        setLog([]);
      }
    };
    const cancelStart = whenIdle(() => {
      sync();
      run();
    });
    return () => {
      cancelStart();
      alive = false;
      observer.disconnect();
      clock.stop();
    };
  }, [reduced]);

  const shownLog = reduced ? FINAL_LOG : log;
  const shownSeal = reduced || sealed;

  const toggle = () => {
    const next = !paused;
    pausedRef.current = next;
    setPaused(next);
    clockRef.current?.setPlaying(!next && visible.current);
    if (next) animation.current?.pause();
    else animation.current?.play();
  };

  return (
    <>
      <figure className="desk" role="img" aria-label={m.hero.visualLabel}>
        <div className="desk__paper--back" aria-hidden="true" />
        <div className="sheet sheet--detail">
          <svg className="clip" viewBox="0 0 26 64" aria-hidden="true" focusable="false">
            <path d="M8 58V12a5 5 0 0 1 10 0v40a8 8 0 0 1-16 0V16" />
          </svg>
          <Shot name="candidate-hero" alt="" sizes="(min-width: 1000px) 38vw, 80vw" />
        </div>
        <div className="loupe" aria-hidden="true">
          <Shot name="audit-loupe" alt="" sizes="(min-width: 1000px) 18vw, 38vw" />
        </div>
        <p className="scribble" aria-hidden="true">
          {m.hero.scribble[0]}
          <br />
          {m.hero.scribble[1]}
          <svg viewBox="0 0 120 60" focusable="false">
            <path d="M4 8c30 2 64 10 92 34m0 0l-14-2m14 2l-3-14" />
          </svg>
        </p>
      <div ref={desk} className={`desk-motion${paused ? " is-paused" : ""}`}>
        <div className="sheet sheet--board">
          <p className="sheet__tab">
            {m.hero.caseTab} · {m.hero.journeyName}
          </p>
          <div className="board-stage">
            <Shot name="board-hero" alt="" sizes="(min-width: 1000px) 50vw, 100vw" />
            <div ref={card} className="journey-card" aria-hidden="true">
              <img className="shot--light" src="/screens/lena-card-light.webp" alt="" width={238} height={106} loading="lazy" decoding="async" />
              <img className="shot--dark" src="/screens/lena-card-dark.webp" alt="" width={238} height={106} loading="lazy" decoding="async" />
            </div>
          </div>
          <svg className={`stamp-seal${shownSeal ? " is-on" : ""}${pressing && !reduced ? " is-pressing" : ""}`} viewBox="0 0 200 200" aria-hidden="true" focusable="false">
            <circle cx="100" cy="100" r="92" />
            <circle cx="100" cy="100" r="78" />
            <path id="seal-arc" d="M30 100a70 70 0 1 1 140 0" fill="none" stroke="none" />
            <text>
              <textPath href="#seal-arc" startOffset="50%" textAnchor="middle">
                {m.hero.sealArc}
              </textPath>
            </text>
            <text className="stamp-seal__big" x="100" y="122" textAnchor="middle">
              {m.hero.sealWord}
            </text>
          </svg>
        </div>
        <div className="ledger" aria-hidden="true">
          <span className="ledger__title">{m.hero.logTitle}</span>
          <ol className="ledger__list">
            {shownLog.map((line) => (
              <li key={line.time}>
                <time>{line.time}</time>
                <span>{line.text}</span>
              </li>
            ))}
          </ol>
        </div>
      </div>
      </figure>
      <button type="button" className="playpause" onClick={toggle} aria-pressed={paused} hidden={reduced}>
        <span className="playpause__icon" aria-hidden="true" />
        <span>{paused ? m.hero.play : m.hero.pause}</span>
        <span className="sr-only">{m.hero.pauseSuffix}</span>
      </button>
    </>
  );
}
