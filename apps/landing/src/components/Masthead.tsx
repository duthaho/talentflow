import { messages as m } from "@/messages";
import { REPO_URL } from "@/site";

import { ThemeToggle } from "./ThemeToggle";
import { Wordmark } from "./Wordmark";

export function Masthead({ sections = true }: { sections?: boolean }) {
  return (
    <header className="masthead">
      <Wordmark />
      {sections && (
        <nav className="masthead__nav" aria-label={m.nav.primary}>
          <a href="#demo">{m.nav.demo}</a>
          <a href="#inside">{m.nav.inside}</a>
          <a href="#product">{m.nav.product}</a>
          <a href="#run">{m.nav.run}</a>
        </nav>
      )}
      <div className="masthead__end">
        <ThemeToggle />
        <a className="btn btn--small" href={REPO_URL}>
          {m.nav.github}
        </a>
      </div>
    </header>
  );
}
