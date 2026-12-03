import { messages as m } from "@/messages";
import { AUTHOR_URL, REPO_URL } from "@/site";

export function BuiltBy() {
  const [before, after] = m.builtBy.body.split("{author}");
  return (
    <section className="built section" aria-labelledby="built-title">
      <div>
        <p className="kicker">{m.builtBy.kicker}</p>
        <h2 id="built-title" className="section-title">
          {m.builtBy.title}
        </h2>
        <p className="built__body">
          {before}
          <a className="link" href={AUTHOR_URL}>
            {m.builtBy.author}
          </a>
          {after}
        </p>
        <p className="built__links">
          <a className="link" href={REPO_URL}>
            {m.builtBy.repo}
          </a>
          <a className="link" href={AUTHOR_URL}>
            {m.builtBy.profile}
          </a>
        </p>
      </div>
      <div className="stack">
        <h3>{m.builtBy.stackTitle}</h3>
        <ul>
          {m.builtBy.stack.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}
