#!/usr/bin/env node
// Screenshots of the robot models, and a frame-rate sample of the console with them loaded.
//
// Usage: NODE_PATH=<dir with playwright-core> node scripts/screenshot_robots.cjs [base_url] [out_dir]
// Writes operations.png (console, both robots in view) and closeup_<robot id>.png per robot,
// taken with the fleet panel's Follow button. Prints the measured frames per second.

const { chromium } = require("playwright-core");
const fs = require("fs");
const path = require("path");

const base = process.argv[2] || "http://127.0.0.1:8090";
const out = process.argv[3] || path.join(process.cwd(), "screenshots", "robots");
const exe = process.env.CHROME_PATH || ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(fs.existsSync);

/** Frames rendered per second over ms milliseconds, counted with requestAnimationFrame. */
const sampleFps = (page, ms) =>
  page.evaluate((ms) => new Promise((done) => {
    let n = 0;
    const t0 = performance.now();
    const tick = () => (performance.now() - t0 < ms ? (n++, requestAnimationFrame(tick)) : done((n * 1000) / ms));
    requestAnimationFrame(tick);
  }), ms);

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: exe, args: ["--use-gl=angle", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => (m.type() === "error" || m.type() === "warning") && errors.push(m.text()));

  await page.goto(`${base}/#console`, { waitUntil: "load" });
  await page.waitForTimeout(7000); // models load, robots start walking
  await page.screenshot({ path: path.join(out, "operations.png") });
  console.log(`console fps: ${(await sampleFps(page, 4000)).toFixed(1)}`);

  const robots = await (await fetch(`${base}/api/robots`)).json();
  for (const r of robots) {
    const card = page.locator("section").filter({ hasText: "Fleet" }).locator("div.cursor-pointer").filter({ hasText: r.name });
    await card.first().click(); // select, which reveals the card's buttons
    await card.first().getByRole("button", { name: "Follow" }).click();
    await page.waitForTimeout(3000);
    await page.screenshot({ path: path.join(out, `closeup_${r.id}.png`) });
    console.log(`close-up ${r.id} fps: ${(await sampleFps(page, 3000)).toFixed(1)}`);
    await card.first().getByRole("button", { name: "Follow" }).click();
    await card.first().click();
  }
  if (errors.length) console.log("page messages:\n" + [...new Set(errors)].join("\n"));
  await browser.close();
})();
