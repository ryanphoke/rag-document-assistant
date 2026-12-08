// Record docs/demo.gif: a question typed into the running app and its answer
// streaming in with citations. Needs the app running with a real ANTHROPIC_API_KEY
// (one question, about 2-3 cents).
//
//   docker compose up -d
//   cd frontend && npm run gif
//
// Frames are screenshots taken while the answer streams, so no ffmpeg is needed.
// Identical consecutive frames are merged to keep the file small.
import { chromium } from "playwright";
import gifenc from "gifenc"; // CommonJS: named imports don't resolve
import pngjs from "pngjs";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const { GIFEncoder, quantize, applyPalette } = gifenc;
const { PNG } = pngjs;

const APP = process.env.APP_URL ?? "http://localhost:8080";
const OUT = process.env.OUT ?? fileURLToPath(new URL("../../docs/demo.gif", import.meta.url));
const QUESTION = process.env.QUESTION ?? "How should we get rid of old company computers and hard drives safely?";
const VIEWPORT = { width: 1100, height: 720 };
const FRAME_MS = 120; // capture interval
const HOLD_MS = 4000; // how long the finished answer stays on screen

let browser;
for (const channel of ["chrome", "msedge", undefined]) {
  try { browser = await chromium.launch({ channel }); break; } catch { /* next */ }
}
if (!browser) throw new Error("No Chrome/Edge found. Run `npx playwright install chromium`.");
const page = await browser.newPage({ viewport: VIEWPORT, deviceScaleFactor: 1 });
await page.goto(APP);
await page.waitForSelector(".docs li");

const frames = []; // { png: Buffer, at: ms }
let recording = true;
const t0 = Date.now();
const capture = (async () => {
  while (recording) {
    const started = Date.now();
    frames.push({ png: await page.screenshot(), at: started - t0 });
    await new Promise((r) => setTimeout(r, Math.max(0, FRAME_MS - (Date.now() - started))));
  }
})();

await page.waitForTimeout(600);
await page.click(".composer input");
await page.keyboard.type(QUESTION, { delay: 28 });
await page.waitForTimeout(400);
await page.click(".composer button");
await page.locator(".turn .metrics, .turn .error").first().waitFor({ timeout: 180_000 });
// Keep the newest text in view while it streams, as a user would see it.
await page.waitForTimeout(HOLD_MS);
recording = false;
await capture;
await browser.close();

// Encode: merge identical frames, then one palette per frame.
const gif = GIFEncoder();
let kept = 0;
for (let i = 0; i < frames.length; i++) {
  const next = frames[i + 1];
  if (next && next.png.equals(frames[i].png)) {
    next.at = frames[i].at; // extend the next frame back over this duplicate
    continue;
  }
  const end = next ? next.at : frames[i].at + HOLD_MS / 2;
  const { width, height, data } = PNG.sync.read(frames[i].png);
  const palette = quantize(data, 256);
  gif.writeFrame(applyPalette(data, palette), width, height, {
    palette,
    delay: Math.max(20, end - frames[i].at),
  });
  kept++;
}
gif.finish();
writeFileSync(OUT, gif.bytes());
console.log(`Wrote ${OUT}: ${kept} frames from ${frames.length} captures, ${(gif.bytes().length / 1e6).toFixed(1)} MB`);
