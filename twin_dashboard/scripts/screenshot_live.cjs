#!/usr/bin/env node
// Screenshots of the live views and the frame rate each CCTV tile receives with every camera shown.
//
// Usage: NODE_PATH=<dir with playwright-core> node scripts/screenshot_live.cjs [base_url] [out_dir]
// Writes cctv_wall.png, cctv_enlarged.png and operations.png, and prints per-camera frames per
// second measured in the browser while the CCTV wall shows all cameras.

const { chromium } = require("playwright-core");
const fs = require("fs");
const path = require("path");

const base = process.argv[2] || "http://127.0.0.1:8090";
const out = process.argv[3] || path.join(process.cwd(), "screenshots", "live");
const exe = process.env.CHROME_PATH || ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(fs.existsSync);

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: exe, args: ["--use-gl=angle", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const shot = async (name) => {
    await page.screenshot({ path: path.join(out, name) });
    console.log("wrote", path.join(out, name));
  };

  await page.goto(`${base}/#cctv`, { waitUntil: "load" });
  await page.waitForTimeout(9000); // subscriptions start on demand; let five seconds of frames arrive
  await shot("cctv_wall.png");
  const rates = await page.evaluate(() => window.__twinCameraRates());
  const vals = Object.values(rates);
  console.log("frames per second per tile (all cameras on the wall):");
  for (const [cam, fps] of Object.entries(rates).sort()) console.log(`  ${cam}: ${fps.toFixed(1)}`);
  if (vals.length) console.log(`  mean ${(vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(1)} over ${vals.length} tiles`);

  await page.locator("[data-camera-tile]").nth(3).dblclick();
  await page.waitForTimeout(3000);
  await shot("cctv_enlarged.png");
  await page.keyboard.press("Escape");

  await page.goto(`${base}/#console`, { waitUntil: "load" });
  await page.waitForTimeout(14000); // camera subscriptions restart after the page change
  await shot("operations.png");
  await browser.close();
})();
