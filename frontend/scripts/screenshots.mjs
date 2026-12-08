// Capture portfolio screenshots of the running app (needs a real ANTHROPIC_API_KEY).
//
//   docker compose up -d          # app on http://localhost:8080
//   cd frontend && npm run screenshots
//
// Uses an installed Chrome or Edge, so no Playwright browser download is needed.
// Set APP_URL to point elsewhere and VIDEO=1 to also record a .webm walkthrough.
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const APP = process.env.APP_URL ?? "http://localhost:8080";
const OUT = path.join(
  process.env.OUT_DIR ?? fileURLToPath(new URL("../../docs/screenshots/", import.meta.url)),
  path.sep,
);
mkdirSync(OUT, { recursive: true });

async function launch() {
  for (const channel of ["chrome", "msedge", undefined]) {
    try {
      return await chromium.launch({ channel });
    } catch {
      /* try the next browser */
    }
  }
  throw new Error("No Chrome/Edge found. Run `npx playwright install chromium`.");
}

const browser = await launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
  deviceScaleFactor: 2,
  ...(process.env.VIDEO ? { recordVideo: { dir: OUT, size: { width: 1440, height: 1000 } } } : {}),
});
const page = await context.newPage();

async function askAndWait(question) {
  const before = await page.locator(".turn").count();
  await page.fill(".composer input", question);
  await page.click(".composer button");
  const turn = page.locator(".turn").nth(before);
  await turn.locator(".metrics, .error").waitFor({ timeout: 180_000 });
  return turn;
}

await page.goto(APP);
await page.waitForSelector(".docs li");

// 1. A question answered with citations.
const turn = await askAndWait("Which password hashing algorithm should I use, and with what settings?");
await page.waitForTimeout(400);
// Hero shot: start at the question so it reads top to bottom.
await turn.evaluate((el) => el.scrollIntoView({ block: "start" }));
await page.waitForTimeout(300);
await page.screenshot({ path: OUT + "chat-answer.png" });

// Full answer: grow the window until the whole turn fits, so the chat's own scroll area can't clip it.
const { height } = await turn.boundingBox();
await page.setViewportSize({ width: 1440, height: Math.ceil(height) + 400 });
await page.waitForTimeout(300);
await turn.scrollIntoViewIfNeeded();
await turn.screenshot({ path: OUT + "answer-with-citations.png" });
await page.setViewportSize({ width: 1440, height: 1000 });

// 2. A question the documents don't cover: the assistant declines instead of guessing.
const declined = await askAndWait("What does GDPR require for data breach notification?");
await declined.screenshot({ path: OUT + "not-in-documents.png" });

// 3. The cost and latency log.
await page.goto(APP + "/stats");
await page.waitForSelector(".tile");
await page.screenshot({ path: OUT + "stats.png", fullPage: true });

await context.close();
await browser.close();
console.log("Screenshots written to", OUT);
