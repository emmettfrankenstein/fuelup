// Load the map page in headless Chromium and report whether the map and its tiles render.
// usage: node scripts/map_check.js "http://127.0.0.1:8000/api/route/map/?start=...&finish=..."
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  const problems = [];
  page.on("console", (m) => m.type() === "error" && problems.push("console: " + m.text()));
  page.on("pageerror", (e) => problems.push("page error: " + e.message));
  page.on("response", (r) => r.status() >= 400 && problems.push(`HTTP ${r.status()} ${r.url()}`));
  await page.goto(process.argv[2], { waitUntil: "load" });
  const ok = await page
    .waitForFunction(() => window.fuelMap && window.fuelMap.loaded() && window.fuelMap.areTilesLoaded(), null, { timeout: 30000 })
    .then(() => true, () => false);
  const markers = await page.locator(".maplibregl-marker").count();
  console.log(`map loaded with tiles: ${ok}; markers: ${markers}`);
  problems.forEach((p) => console.log(p));
  await browser.close();
  process.exit(ok && problems.length === 0 ? 0 : 1);
})();
