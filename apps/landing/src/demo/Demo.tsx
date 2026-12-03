"use client";

import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";

import { format, messages as m } from "@/messages";

import { type Accepted, type Candidate, type DemoState, initialState, isClosed, move, type Refusal, type Stage, STAGES } from "./engine";

type Filter = Stage | "all";
type Outcome = { candidate: Candidate; result: Accepted | Refusal; serial: number } | null;

const label = (stage: Stage) => m.stages[stage];
const json = (value: unknown) => JSON.stringify(value, null, 2);

export function Demo() {
  const [state, setState] = useState<DemoState>(initialState);
  const [filter, setFilter] = useState<Filter>("all");
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [announcement, setAnnouncement] = useState("");
  const serial = useRef(0);
  const ids = useId();
  const moveButtons = useRef(new Map<string, HTMLButtonElement>());
  const menuRef = useRef<HTMLUListElement>(null);
  const tabsRef = useRef<HTMLDivElement>(null);
  const showAllRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    menuRef.current?.querySelector<HTMLButtonElement>("[role=menuitem]")?.focus();
  }, [menuFor]);

  useEffect(() => {
    if (!menuFor) return;
    const close = (event: MouseEvent) => {
      if (!(event.target as Element).closest(".row__act")) setMenuFor(null);
    };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, [menuFor]);

  const counts = STAGES.reduce<Record<string, number>>((acc, stage) => {
    acc[stage] = state.candidates.filter((c) => c.stage === stage).length;
    return acc;
  }, {});
  const tabs: Filter[] = ["all", ...STAGES];
  const visible = state.candidates.filter((c) => filter === "all" || c.stage === filter);

  // Keep keyboard focus in the demo when the moved row leaves the filtered list: the next visible row,
  // else the previous one, else the empty-state control.
  const focusAfterMove = (candidate: Candidate, nextState: DemoState) => {
    const shown = (c: Candidate) => filter === "all" || c.stage === filter;
    const before = visible.map((c) => c.id);
    const after = new Set(nextState.candidates.filter(shown).map((c) => c.id));
    const index = before.indexOf(candidate.id);
    const target =
      [candidate.id, ...before.slice(index + 1), ...before.slice(0, index).reverse()].find((id) => after.has(id)) ?? null;
    requestAnimationFrame(() => (target ? moveButtons.current.get(target) : showAllRef.current)?.focus());
  };

  const attempt = (candidate: Candidate, to: Stage) => {
    const next = move(state, candidate.id, to);
    serial.current += 1;
    setState(next.state);
    setMenuFor(null);
    setOutcome({ candidate, result: next.result, serial: serial.current });
    if (next.result.ok) {
      const { move: done } = next.result;
      setAnnouncement(format(m.demo.liveMoved, { name: candidate.name, stage: label(to), version: done.candidate.version }));
    } else {
      setAnnouncement(format(m.demo.liveRefused, { detail: next.result.detail }));
    }
    focusAfterMove(candidate, next.state);
  };

  const showAll = () => {
    setFilter("all");
    requestAnimationFrame(() => tabsRef.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')?.focus());
  };

  const reset = () => {
    setState(initialState());
    setFilter("all");
    setMenuFor(null);
    setOutcome(null);
    setAnnouncement(m.demo.resetDone);
  };

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const keys: Record<string, number> = { ArrowRight: 1, ArrowLeft: -1 };
    let index = tabs.indexOf(filter);
    if (event.key in keys) index = (index + keys[event.key] + tabs.length) % tabs.length;
    else if (event.key === "Home") index = 0;
    else if (event.key === "End") index = tabs.length - 1;
    else return;
    event.preventDefault();
    setFilter(tabs[index]);
    requestAnimationFrame(() => tabsRef.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')?.focus());
  };

  const onMenuKey = (event: KeyboardEvent<HTMLUListElement>, candidateId: string) => {
    const items = [...(menuRef.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]") ?? [])];
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    const focus = (i: number) => items[(i + items.length) % items.length]?.focus();
    if (event.key === "Escape") {
      event.preventDefault();
      setMenuFor(null);
      moveButtons.current.get(candidateId)?.focus();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      focus(index + 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      focus(index - 1);
    } else if (event.key === "Home") {
      event.preventDefault();
      focus(0);
    } else if (event.key === "End") {
      event.preventDefault();
      focus(items.length - 1);
    } else if (event.key === "Tab") {
      setMenuFor(null);
    }
  };

  const tabId = (f: Filter) => `${ids}-tab-${f}`;
  const panelId = `${ids}-panel`;

  return (
    <div className="folder">
      <div className="folder__tabs" role="tablist" aria-label={m.demo.tabsLabel} ref={tabsRef}>
        {tabs.map((f) => (
          <button
            key={f}
            id={tabId(f)}
            type="button"
            role="tab"
            className="ftab"
            aria-selected={filter === f}
            aria-controls={panelId}
            tabIndex={filter === f ? 0 : -1}
            onClick={() => setFilter(f)}
            onKeyDown={onTabKey}
          >
            {f === "all" ? m.demo.all : label(f)}
            <span className="ftab__count">{f === "all" ? state.candidates.length : counts[f]}</span>
          </button>
        ))}
      </div>
      <div className="folder__body">
        <div className="register" role="tabpanel" id={panelId} aria-labelledby={tabId(filter)}>
          <p className="register__req">
            <span>{m.requisition.title}</span>
            <span className="register__sample">
              <span className="dot" aria-hidden="true" />
              {m.demo.sample}
            </span>
          </p>
          {visible.length === 0 && filter !== "all" && (
            <div className="register__empty" tabIndex={-1}>
              <p id={`${ids}-empty`}>{format(m.demo.emptyStage, { stage: label(filter) })}</p>
              <button type="button" className="btn btn--ghost btn--small" ref={showAllRef} aria-describedby={`${ids}-empty`} onClick={showAll}>
                {m.demo.showAll}
              </button>
            </div>
          )}
          <ul className="register__list">
            {visible.map((c) => {
              const index = state.candidates.indexOf(c);
              const open = menuFor === c.id;
              const stamp = outcome?.candidate.id === c.id ? outcome : null;
              return (
                <li key={c.id} className="row">
                  <span className="row__no" aria-hidden="true">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <div>
                    <div className="row__name">{c.name}</div>
                    <div className="row__meta">
                      <span className={`row__stage${isClosed(c.stage) ? " row__stage--end" : ""}`}>{label(c.stage)}</span>
                      <span className="row__version">{format(m.demo.versionShort, { version: c.version })}</span>
                    </div>
                  </div>
                  <div className="row__act">
                    <button
                      type="button"
                      className="move"
                      aria-haspopup="menu"
                      aria-expanded={open}
                      aria-label={format(m.demo.moveLabel, { name: c.name, stage: label(c.stage) })}
                      ref={(el) => {
                        if (el) moveButtons.current.set(c.id, el);
                        else moveButtons.current.delete(c.id);
                      }}
                      onClick={() => setMenuFor(open ? null : c.id)}
                    >
                      {m.demo.move}
                    </button>
                    {open && (
                      <ul className="menu" role="menu" aria-label={format(m.demo.menuLabel, { name: c.name })} ref={menuRef} onKeyDown={(e) => onMenuKey(e, c.id)}>
                        <li className="menu__label" role="presentation">
                          {m.demo.menuHeading}
                        </li>
                        {STAGES.filter((s) => s !== c.stage).map((s) => (
                          <li key={s} role="none">
                            <button type="button" role="menuitem" tabIndex={-1} onClick={() => attempt(c, s)}>
                              {label(s)}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                  {stamp && (
                    <span key={stamp.serial} className={`row-stamp${stamp.result.ok ? " row-stamp--ok" : ""}`} aria-hidden="true">
                      {stamp.result.ok ? m.demo.stampMoved : m.demo.stampRefused}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="register__foot">
            <p className="hint">{format(m.demo.hint, { name: m.demo.hintName, stage: m.demo.hintStage })}</p>
            <button type="button" className="btn btn--ghost" onClick={reset}>
              {m.demo.reset}
            </button>
          </div>
        </div>
        <section className="outcome" aria-labelledby={`${ids}-outcome`}>
          <h3 id={`${ids}-outcome`} className="outcome__title">
            {m.demo.outcomeTitle}
          </h3>
          {outcome ? <OutcomeView key={outcome.serial} outcome={outcome} /> : <p className="outcome__empty">{m.demo.empty}</p>}
          {state.moves.length > 0 && (
            <ol className="outcome__history" aria-label={m.demo.historyLabel}>
              {state.moves.map((done) => (
                <li key={done.envelope.id as string}>
                  {format(m.demo.historyItem, { name: done.candidate.name, from: label(done.from), to: label(done.to) })}
                </li>
              ))}
            </ol>
          )}
          <p className="register__sample">{m.demo.simulation}</p>
        </section>
      </div>
      <p className="sr-only" role="status" aria-live="polite">
        {announcement}
      </p>
    </div>
  );
}

function OutcomeView({ outcome }: { outcome: NonNullable<Outcome> }) {
  const { candidate, result } = outcome;
  if (!result.ok) {
    return (
      <div className="outcome__verdict" data-testid="verdict">
        <b>{m.demo.refusedHead}</b>
        <p>{result.detail}</p>
        <small>{m.demo.refusedStatus}</small>
      </div>
    );
  }
  const done = result.move;
  const hiredWithOffer = done.from === "offer_approved" && done.to === "hired";
  return (
    <>
      <div className="outcome__verdict outcome__verdict--ok" data-testid="verdict">
        <b>{m.demo.movedHead}</b>
        <p>{format(m.demo.movedBody, { name: candidate.name, stage: label(done.to) })}</p>
        {hiredWithOffer && <small>{format(m.demo.approvedOfferNote, { name: candidate.name })}</small>}
      </div>
      <ol className="outcome__steps">
        {(["rules", "record", "notify"] as const).map((step) => (
          <li key={step}>
            <span className="tick" aria-hidden="true" />
            <span>
              <b>{m.demo.steps[step].title}</b> {m.demo.steps[step].body}
            </span>
          </li>
        ))}
      </ol>
      <dl className="server">
        <div>
          <dt>{m.demo.versionLabel}</dt>
          <dd>
            <span className="server__version" data-testid="version">
              {format(m.demo.versionValue, { from: done.previousVersion, to: done.candidate.version })}
            </span>
            <span className="server__note">{m.demo.versionNote}</span>
          </dd>
        </div>
        <div>
          <dt>{m.demo.auditLabel}</dt>
          <dd>
            <pre className="code" tabIndex={0} aria-label={m.demo.auditLabel} data-testid="audit">
              {json(done.audit)}
            </pre>
          </dd>
        </div>
        <div>
          <dt>{m.demo.envelopeLabel}</dt>
          <dd>
            <pre className="code" tabIndex={0} aria-label={m.demo.envelopeLabel} data-testid="envelope">
              {json(done.envelope)}
            </pre>
            <span className="server__note">{m.demo.envelopeNote}</span>
          </dd>
        </div>
      </dl>
    </>
  );
}
