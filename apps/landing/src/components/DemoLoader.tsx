"use client";

import { type ComponentType, useEffect, useState } from "react";

import { whenIdle } from "@/lib/idle";
import { messages as m } from "@/messages";

// The demo is split out of the initial bundle and imported once the page is idle after load (AC16).
export function DemoLoader() {
  const [Demo, setDemo] = useState<ComponentType | null>(null);

  useEffect(
    () =>
      whenIdle(() => {
        import("@/demo/Demo").then((mod) => setDemo(() => mod.Demo));
      }),
    [],
  );

  if (!Demo) {
    return (
      <div className="demo__placeholder" role="status">
        {m.demo.loading}
      </div>
    );
  }
  return <Demo />;
}
