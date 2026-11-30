// Usage: node contrast.mjs — prints WCAG 2.2 contrast ratios for the token pairs each concept uses.
const pairs = {
  "case-file light": {
    bg: { paper: "#f4efe6", "paper-2": "#ebe4d6" },
    fg: { ink: "#1b1a17", "ink-2": "#57524a", stamp: "#b8321b", ok: "#1f5c3a", focus: "#1d4ed8" },
  },
  "case-file dark": {
    bg: { paper: "#17150f", "paper-2": "#211e17" },
    fg: { ink: "#ede6d8", "ink-2": "#b2a994", stamp: "#ff6f52", ok: "#7fd3a2", focus: "#93b4ff" },
  },
  "signal-path dark": {
    bg: { bg: "#0e1012", panel: "#15181b" },
    fg: { text: "#e8eaec", muted: "#9aa3ad", signal: "#f2b134", fail: "#ff7a6b", focus: "#7cc4ff" },
  },
  "signal-path light": {
    bg: { bg: "#f4f5f2", panel: "#ffffff" },
    fg: { text: "#121416", muted: "#555c63", signal: "#8a4b00", fail: "#b42318", focus: "#0b5cad" },
  },
};
const buttons = {
  "case-file light: paper on ink (primary button)": ["#f4efe6", "#1b1a17"],
  "case-file light: stamp-ink on stamp (button hover)": ["#fdf8f1", "#b8321b"],
  "case-file dark: paper on ink (primary button)": ["#17150f", "#ede6d8"],
  "case-file dark: stamp-ink on stamp (button hover)": ["#17150f", "#ff6f52"],
  "signal-path dark: signal-ink on signal (primary button)": ["#0e1012", "#f2b134"],
  "signal-path light: signal-ink on signal (primary button)": ["#ffffff", "#8a4b00"],
};

const lum = (hex) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a, b) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
};

let fail = 0;
for (const [theme, { bg, fg }] of Object.entries(pairs)) {
  for (const [bn, b] of Object.entries(bg)) {
    for (const [fn, f] of Object.entries(fg)) {
      const r = ratio(f, b);
      const ok = fn === "focus" ? r >= 3 : r >= 4.5;
      if (!ok) fail += 1;
      console.log(`${ok ? "PASS" : "FAIL"}  ${theme.padEnd(18)} ${fn.padEnd(7)} on ${bn.padEnd(8)} ${r.toFixed(2)}:1`);
    }
  }
}
for (const [name, [f, b]] of Object.entries(buttons)) {
  const r = ratio(f, b);
  if (r < 4.5) fail += 1;
  console.log(`${r >= 4.5 ? "PASS" : "FAIL"}  ${name} ${r.toFixed(2)}:1`);
}
process.exit(fail ? 1 : 0);
