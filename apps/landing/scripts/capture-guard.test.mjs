import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { assertFictional, METADATA_FREE, pngChunks, stripPng, webpChunks } from "./capture-guard.mjs";

const PUBLIC = fileURLToPath(new URL("../public", import.meta.url));
const card = (id, text) => ({ id, text });
const ok = { text: "Sample Tenant\nLena Fischer\nlena.fischer@example.test", cards: [card("c0a8f1e2-0003-4f6b-8a10-000000000003", "Lena Fischer")] };

describe("capture guard (AC25)", () => {
  it("accepts the fixture set", () => {
    expect(() => assertFictional(ok, "board")).not.toThrow();
  });

  it.each([
    ["another tenant", { ...ok, text: ok.text.replace("Sample Tenant", "Acme Corp") }, /tenant/],
    ["a real address", { ...ok, text: `${ok.text}\njane@gmail.com` }, /non-fictional address/],
    ["a phone number", { ...ok, text: `${ok.text}\n+84 912 345 678` }, /phone/],
    ["an unknown candidate id", { ...ok, cards: [card("0b9a3c1e-1111-4222-8333-444455556666", "Lena Fischer")] }, /not in the fixture set/],
    ["an unknown candidate name", { ...ok, cards: [card("c0a8f1e2-0003-4f6b-8a10-000000000003", "Jane Real")] }, /no fixture name/],
    ["an empty board", { ...ok, cards: [] }, /no candidate cards/],
  ])("refuses %s", (_label, snapshot, message) => {
    expect(() => assertFictional(snapshot, "board")).toThrow(message);
  });

  it("strips PNG metadata chunks", () => {
    const chunk = (type, data) => {
      const b = Buffer.alloc(12 + data.length);
      b.writeUInt32BE(data.length, 0);
      b.write(type, 4, "latin1");
      data.copy(b, 8);
      return b;
    };
    const sig = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    const png = Buffer.concat([sig, chunk("IHDR", Buffer.alloc(13)), chunk("tEXt", Buffer.from("Author\0someone")), chunk("eXIf", Buffer.alloc(4)), chunk("IDAT", Buffer.alloc(2)), chunk("IEND", Buffer.alloc(0))]);
    expect(pngChunks(stripPng(png)).map((c) => c.type)).toEqual(["IHDR", "IDAT", "IEND"]);
  });

  it("ships images without metadata", () => {
    const files = readdirSync(path.join(PUBLIC, "screens"));
    expect(files.length).toBeGreaterThan(0);
    for (const file of files) {
      const chunks = webpChunks(readFileSync(path.join(PUBLIC, "screens", file)));
      expect(chunks.filter((c) => !METADATA_FREE.webp.has(c)), file).toEqual([]);
    }
    for (const file of ["og.png", "apple-touch-icon.png", "icon-192.png", "icon-512.png"]) {
      const types = pngChunks(readFileSync(path.join(PUBLIC, file))).map((c) => c.type);
      expect(types.filter((t) => !METADATA_FREE.png.has(t)), file).toEqual([]);
    }
  });
});
