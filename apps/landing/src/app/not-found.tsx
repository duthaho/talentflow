import Link from "next/link";

import type { Metadata } from "next";

import { Footer } from "@/components/Footer";
import { Masthead } from "@/components/Masthead";
import { messages as m } from "@/messages";

export const metadata: Metadata = {
  title: m.meta.notFoundTitle,
};

export default function NotFound() {
  return (
    <>
      <Masthead sections={false} />
      <main className="lost">
        <svg className="lost__seal" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
          <circle cx="60" cy="60" r="54" />
          <circle cx="60" cy="60" r="45" />
          <text x="60" y="70" textAnchor="middle">
            {m.notFound.kicker.replace(/\D/g, "")}
          </text>
        </svg>
        <p className="kicker">{m.notFound.kicker}</p>
        <h1 className="section-title">{m.notFound.title}</h1>
        <p>{m.notFound.body}</p>
        <Link className="btn" href="/" prefetch={false}>
          {m.notFound.home}
        </Link>
      </main>
      <Footer />
    </>
  );
}
