import { blobUrl, PATTERNS } from "@/content/patterns";
import { format, messages as m } from "@/messages";

import { RecordLoupe } from "./RecordLoupe";

export function Patterns() {
  return (
    <section id="inside" className="section" aria-labelledby="inside-title">
      <div className="section-head">
        <p className="kicker">{m.inside.kicker}</p>
        <h2 id="inside-title" className="section-title">
          {m.inside.title}
        </h2>
        <p className="section-lede">{m.inside.lede}</p>
      </div>
      <ol className="patterns">
        {PATTERNS.map((pattern, index) => {
          const copy = m.inside.patterns[pattern.id];
          const links = [
            { kind: m.inside.code, href: blobUrl(pattern.code) },
            { kind: m.inside.tests, href: blobUrl(pattern.tests) },
            ...(pattern.adr ? [{ kind: format(m.inside.adr, { number: pattern.adr.number }), href: blobUrl(pattern.adr.path) }] : []),
          ];
          return (
            <li key={pattern.id} className="pattern reveal">
              <span className="pattern__no" aria-hidden="true">
                {String(index + 1).padStart(2, "0")}
              </span>
              <h3>{copy.name}</h3>
              <p>{copy.why}</p>
              <ul className="pattern__links">
                {links.map((link) => (
                  <li key={link.kind}>
                    <a href={link.href} aria-label={format(m.inside.linkLabel, { kind: link.kind, pattern: copy.name })}>
                      {link.kind}
                    </a>
                  </li>
                ))}
              </ul>
            </li>
          );
        })}
      </ol>
      <RecordLoupe />
    </section>
  );
}
