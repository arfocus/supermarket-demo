#!/usr/bin/env node
// Capture 1920x1080 screenshots of the console views with headless Chrome.
//
// Usage: NODE_PATH=<dir with playwright-core> node scripts/screenshot.cjs [base_url] [out_dir]
// Needs the playwright-core package and a local Chrome or Chromium (CHROME_PATH overrides the binary).
// Writes console.png, console_selected.png, cctv_wall.png, cctv_enlarged.png and inventory.png.

const { chromium } = require("playwright-core");
const fs = require("fs");
const path = require("path");

const base = process.argv[2] || "http://127.0.0.1:8090";
const out = process.argv[3] || path.join(process.cwd(), "screenshots");
const exe = process.env.CHROME_PATH || ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(fs.existsSync);

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: exe, args: ["--use-gl=angle", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  const shot = async (name) => {
    await page.screenshot({ path: path.join(out, name) });
    console.log("wrote", path.join(out, name));
  };

  await page.goto(`${base}/#console`, { waitUntil: "load" });
  await page.waitForTimeout(6000); // let feeds, poses and events arrive
  await shot("console.png");

  // Select the first robot and a camera from the grid to show highlight states.
  await page.locator("section").filter({ hasText: "Fleet" }).locator("div.cursor-pointer").first().click();
  await page.locator("[data-camera-tile]").nth(3).click();
  await page.waitForTimeout(1500);
  await shot("console_selected.png");

  await page.goto(`${base}/#cctv`, { waitUntil: "load" });
  await page.waitForTimeout(4000);
  await shot("cctv_wall.png");
  await page.locator("[data-camera-tile]").nth(2).dblclick();
  await page.waitForTimeout(2500);
  await shot("cctv_enlarged.png");
  await page.keyboard.press("Escape");

  await page.goto(`${base}/#inventory`, { waitUntil: "load" });
  await page.waitForTimeout(3500);
  await shot("inventory.png");

  if (errors.length) console.log("page errors:\n" + errors.join("\n"));
  await browser.close();
})();
