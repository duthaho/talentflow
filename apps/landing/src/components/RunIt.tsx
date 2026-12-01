import { messages as m } from "@/messages";
import { QUICK_START_URL } from "@/site";

import { CopyButton } from "./CopyButton";

export function RunIt() {
  return (
    <section id="run" className="run section" aria-labelledby="run-title">
      <div>
        <p className="kicker">{m.run.kicker}</p>
        <h2 id="run-title" className="section-title">
          {m.run.title}
        </h2>
        <p className="section-lede">{m.run.lede}</p>
        <p className="run__pre">{m.run.prerequisites}</p>
        <a className="link" href={QUICK_START_URL}>
          {m.run.quickStart} <span aria-hidden="true">→</span>
        </a>
      </div>
      <div className="carbon">
        <div className="carbon__bar">
          <span className="carbon__label">{m.run.terminal}</span>
          <CopyButton text={m.run.commands.join(" && ")} />
        </div>
        <pre className="carbon__body" tabIndex={0} aria-label={m.run.terminal}>
          <code>
            {m.run.commands.map((line) => (
              <span key={line}>
                <span className="prompt" aria-hidden="true">
                  ${" "}
                </span>
                {line}
                {"\n"}
              </span>
            ))}
            <span className="ok">{m.run.result}</span>
          </code>
        </pre>
      </div>
    </section>
  );
}
