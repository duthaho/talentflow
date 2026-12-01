// Renders public/favicon.svg into the raster icons (ICO, apple-touch, manifest PNGs), metadata-free.
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

import { stripPng } from "./capture-guard.mjs";

const PUBLIC = fileURLToPath(new URL("../public", import.meta.url));
const svg = readFileSync(path.join(PUBLIC, "favicon.svg"), "utf8");

async function render(page, size, padding) {
  await page.setViewportSize({ width: size, height: size });
  await page.setContent(
    `<html><body style="margin:0;background:#f3eee4;display:grid;place-items:center;width:${size}px;height:${size}px">` +
      `<div style="width:${size - padding * 2}px;height:${size - padding * 2}px">${svg.replace("<svg ", '<svg width="100%" height="100%" ')}</div></body></html>`,
  );
  return stripPng(await page.screenshot({ type: "png", omitBackground: false }));
}

function ico(png, size) {
  const header = Buffer.alloc(22);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(1, 4);
  header.writeUInt8(size, 6);
  header.writeUInt8(size, 7);
  header.writeUInt16LE(1, 10);
  header.writeUInt16LE(32, 12);
  header.writeUInt32LE(png.length, 14);
  header.writeUInt32LE(22, 18);
  return Buffer.concat([header, png]);
}

const browser = await chromium.launch();
const page = await browser.newPage({ colorScheme: "light" });
writeFileSync(path.join(PUBLIC, "favicon.ico"), ico(await render(page, 32, 1), 32));
writeFileSync(path.join(PUBLIC, "apple-touch-icon.png"), await render(page, 180, 24));
writeFileSync(path.join(PUBLIC, "icon-192.png"), await render(page, 192, 26));
writeFileSync(path.join(PUBLIC, "icon-512.png"), await render(page, 512, 70));
await browser.close();
console.log("icons written");
