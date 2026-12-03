"use client";

import { useState } from "react";

import { messages as m } from "@/messages";

export function CopyButton({ text }: { text: string }) {
  const [status, setStatus] = useState("");

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setStatus(m.run.copied);
    } catch {
      setStatus(m.run.copyFailed);
    }
  };

  return (
    <>
      <span className="carbon__status" role="status">
        {status}
      </span>
      <button type="button" className="btn btn--ghost btn--small" onClick={copy}>
        {m.run.copy}
      </button>
    </>
  );
}
