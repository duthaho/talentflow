import Link from "next/link";

import { messages as m } from "@/messages";

export function Seal({ className }: { className: string }) {
  return (
    <svg className={className} viewBox="0 0 40 40" aria-hidden="true" focusable="false">
      <circle cx="20" cy="20" r="18" />
      <circle cx="20" cy="20" r="13.5" />
      <path d="M13 21.5l4.5 4.5L27.5 15" />
    </svg>
  );
}

export function Word() {
  return (
    <span className="wordmark__word">
      {m.wordmark.talent}
      <em>{m.wordmark.flow}</em>
    </span>
  );
}

export function Wordmark() {
  return (
    <Link className="wordmark" href="/" prefetch={false} aria-label={m.nav.home}>
      <Seal className="wordmark__seal" />
      <Word />
    </Link>
  );
}
