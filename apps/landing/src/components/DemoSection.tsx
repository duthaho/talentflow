import { messages as m } from "@/messages";

import { DemoLoader } from "./DemoLoader";

export function DemoSection() {
  return (
    <section id="demo" className="demo section" aria-labelledby="demo-title" tabIndex={-1}>
      <div className="section-head">
        <p className="kicker">{m.demo.kicker}</p>
        <h2 id="demo-title" className="section-title">
          {m.demo.title}
        </h2>
        <p className="section-lede">{m.demo.lede}</p>
      </div>
      <DemoLoader />
    </section>
  );
}
