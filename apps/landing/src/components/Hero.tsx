import { messages as m } from "@/messages";
import { REPO_URL } from "@/site";

import { HeroJourney } from "./HeroJourney";

export function Hero() {
  return (
    <section className="hero section" aria-labelledby="hero-title">
      <div className="hero__copy">
        <p className="eyebrow">
          <span className="eyebrow__dot" aria-hidden="true" />
          {m.hero.eyebrow}
        </p>
        <h1 id="hero-title" className="hero__title">
          {m.hero.titleLines.map((line) => (
            <span key={line} className="line">
              {line}
            </span>
          ))}
          <span className="line line--accent">
            <em>{m.hero.titleAccent}</em>
          </span>
        </h1>
        <p className="hero__lede">{m.hero.lede}</p>
        <div className="hero__actions">
          <a className="btn" href="#demo">
            {m.hero.primary}
          </a>
          <a className="link" href={REPO_URL}>
            {m.hero.secondary} <span aria-hidden="true">→</span>
          </a>
        </div>
      </div>
      <div className="desk-wrap">
        <HeroJourney />
      </div>
    </section>
  );
}
