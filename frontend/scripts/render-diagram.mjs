// Render docs/architecture.svg to docs/architecture.png (for places that don't show SVG).
import { chromium } from "playwright";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const svgPath = fileURLToPath(new URL("../../docs/architecture.svg", import.meta.url));
const pngPath = svgPath.replace(/\.svg$/, ".png");
const svg = readFileSync(svgPath, "utf8");

let browser;
for (const channel of ["chrome", "msedge", undefined]) {
  try { browser = await chromium.launch({ channel }); break; } catch { /* next */ }
}
const page = await browser.newPage({ viewport: { width: 1200, height: 660 }, deviceScaleFactor: 2 });
await page.setContent(`<body style="margin:0">${svg}</body>`);
await page.locator("svg").screenshot({ path: pngPath });
await browser.close();
console.log("Wrote", pngPath);
