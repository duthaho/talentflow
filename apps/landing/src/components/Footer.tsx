import { messages as m } from "@/messages";
import { AUTHOR_URL, LICENSE_URL, REPO_URL } from "@/site";

import { Word } from "./Wordmark";

export function Footer() {
  return (
    <footer className="colophon">
      <div>
        <Word />
        <p>{m.footer.licence}</p>
      </div>
      <ul className="colophon__links">
        <li>
          <a href={REPO_URL}>{m.builtBy.repo}</a>
        </li>
        <li>
          <a href={LICENSE_URL}>{m.footer.licenceLink}</a>
        </li>
        <li>
          <a href={AUTHOR_URL}>{m.builtBy.profile}</a>
        </li>
        <li>{m.footer.privacy}</li>
      </ul>
      <p className="colophon__fine">{m.footer.fonts}</p>
    </footer>
  );
}
