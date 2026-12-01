"use client";

import { useEffect, useState } from "react";

import { messages as m } from "@/messages";

type Theme = "light" | "dark";

// The choice lives in memory only (AC13): no storage, so a reload follows the system preference again.
export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme | null>(null);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const sync = () => setTheme((current) => current ?? (media.matches ? "dark" : "light"));
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  const toggle = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    setTheme(next);
  };

  return (
    <button type="button" className="theme" onClick={toggle} disabled={theme === null}>
      {theme === "dark" ? m.nav.themeToLight : m.nav.themeToDark}
      <span className="sr-only">{m.nav.themeSuffix}</span>
    </button>
  );
}
