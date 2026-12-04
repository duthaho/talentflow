import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import ts from "typescript";
import { describe, expect, it } from "vitest";

import { en } from "./en";

const SRC = path.resolve(__dirname, "..");
const VISIBLE_ATTRS = new Set(["alt", "title", "aria-label", "placeholder", "aria-description"]);

function tsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (statSync(full).isDirectory()) return tsx(full);
    return full.endsWith(".tsx") && !full.endsWith(".test.tsx") ? [full] : [];
  });
}

function hardCoded(file: string): string[] {
  const source = ts.createSourceFile(file, readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node) && /[A-Za-z]/.test(node.text)) found.push(node.text.trim());
    if (ts.isJsxAttribute(node) && VISIBLE_ATTRS.has(node.name.getText()) && node.initializer && ts.isStringLiteral(node.initializer) && /[A-Za-z]/.test(node.initializer.text)) {
      found.push(`${node.name.getText()}="${node.initializer.text}"`);
    }
    if (ts.isJsxExpression(node) && node.expression && ts.isStringLiteral(node.expression) && /[A-Za-z]{2}/.test(node.expression.text)) found.push(node.expression.text);
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(strings);
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

describe("copy (AC7, AC8)", () => {
  it("no component holds hard-coded visible copy", () => {
    const offenders = tsx(SRC).flatMap((file) => hardCoded(file).map((text) => `${path.relative(SRC, file)}: ${text}`));
    expect(offenders).toEqual([]);
  });

  it("states open source only as the Apache-2.0 licence and makes no unverifiable claims", () => {
    const copy = strings(en).join("\n");
    for (const line of copy.split("\n")) {
      if (/open[- ]source/i.test(line)) expect(line).toMatch(/^Open-source stack$|^TalentFlow is open source under the Apache License 2\.0\.$/);
    }
    expect(copy).not.toMatch(/not open source|all rights reserved|no licen[cs]e/i);
    expect(en.footer.fonts).toMatch(/SIL OFL 1\.1/);
    expect(copy).not.toMatch(/trusted by|customers|testimonial|\d[\d,]*\+ (teams|companies)|G2|Capterra|award/i);
  });

  it("contains no address-like strings (C1)", () => {
    expect(strings(en).join("\n")).not.toMatch(/@|mailto:/);
  });
});
