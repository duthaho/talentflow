// The fixed fictional data set the capture is allowed to show (DUTH-164 harness fixtures).
export const TENANT = "Sample Tenant";
export const PEOPLE = [
  "Mai Linh Tran", "Sam Kowalski", "Lena Fischer", "Jonas Weber", "Amara Okafor",
  "Tomás Rivera", "Diego Alvarez", "Priya Raman", "Noor Haddad", "Kenji Mori",
];
const FIXTURE_ID = /^c0a8f1e2-00\d\d-4f6b-8a10-0000000000\d\d$/;
const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
const PHONE = /\+\d[\d ()-]{7,}\d|\(\d{3}\) ?\d{3}-\d{4}|\b\d{3}[ .-]\d{3}[ .-]\d{4}\b/g;

// snapshot: { text: visible page text, cards: [{ id, text }] for every candidate element on the page }.
export function assertFictional({ text, cards }, screen) {
  const problems = [];
  if (!text.includes(TENANT)) problems.push(`tenant "${TENANT}" is not shown`);
  for (const email of text.match(EMAIL) ?? []) {
    if (!email.endsWith("@example.test")) problems.push(`non-fictional address ${email}`);
  }
  for (const phone of text.match(PHONE) ?? []) problems.push(`phone number ${phone}`);
  for (const card of cards) {
    if (!FIXTURE_ID.test(card.id)) problems.push(`candidate ${card.id} is not in the fixture set`);
    if (!PEOPLE.some((name) => card.text.includes(name))) problems.push(`candidate card "${card.text.slice(0, 40)}" shows no fixture name`);
  }
  if (screen === "board" && cards.length === 0) problems.push("no candidate cards rendered; refusing an unknown data set");
  if (problems.length) throw new Error(`Refusing to capture ${screen}: ${problems.join("; ")}`);
}

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const KEEP = new Set(["IHDR", "PLTE", "IDAT", "IEND", "tRNS"]);

export function pngChunks(buffer) {
  if (!buffer.subarray(0, 8).equals(PNG_SIGNATURE)) throw new Error("not a PNG");
  const chunks = [];
  for (let at = 8; at < buffer.length; ) {
    const length = buffer.readUInt32BE(at);
    chunks.push({ type: buffer.toString("latin1", at + 4, at + 8), start: at, end: at + 12 + length });
    at += 12 + length;
  }
  return chunks;
}

export function stripPng(buffer) {
  const kept = pngChunks(buffer).filter((c) => KEEP.has(c.type)).map((c) => buffer.subarray(c.start, c.end));
  return Buffer.concat([PNG_SIGNATURE, ...kept]);
}

export function webpChunks(buffer) {
  if (buffer.toString("latin1", 0, 4) !== "RIFF" || buffer.toString("latin1", 8, 12) !== "WEBP") throw new Error("not a WebP");
  const chunks = [];
  for (let at = 12; at + 8 <= buffer.length; ) {
    const size = buffer.readUInt32LE(at + 4);
    chunks.push(buffer.toString("latin1", at, at + 4));
    at += 8 + size + (size % 2);
  }
  return chunks;
}

// ICCP is the sRGB colour profile Chromium embeds; EXIF and XMP (who, where, when) are never allowed.
export const METADATA_FREE = { png: KEEP, webp: new Set(["VP8 ", "VP8L", "VP8X", "ALPH", "ICCP"]) };
