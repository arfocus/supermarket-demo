// Records the twin dashboard in headless Chrome with the DevTools screencast.
//
// argv[2] is a JSON object: {url, view, duration, warmup, frames_dir, actions, width, height,
// wait_signal}. With wait_signal, recording starts only once at most one tile shows
// NO SIGNAL (the unassigned slot); after 60 s without that the script exits with code 3.
// Opens <url>/#<view>, waits `warmup` seconds for feeds to arrive, then records for
// `duration` seconds. Each frame is written as frames_dir/NNNNNN.jpg and its time
// (seconds from the start) as one line of frames_dir/times.txt. The screencast only
// sends a frame when the page changes, so times are irregular.
// actions: [{at: seconds, click: "visible text"} | {at, dblclick_selector: "css", nth}
//           | {at, key: "Escape"} | {at, scroll: pixels, selector: "css"}].
const fs = require('fs');
const path = require('path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const o = JSON.parse(process.argv[2]);
const exe = process.env.CHROME_PATH || ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find(fs.existsSync);

async function act(page, a) {
  if (a.click) await page.getByText(a.click, { exact: true }).first().click();
  else if (a.dblclick_selector) await page.locator(a.dblclick_selector).nth(a.nth || 0).dblclick();
  else if (a.key) await page.keyboard.press(a.key);
  else if (a.scroll) await page.locator(a.selector).first().evaluate((el, dy) => el.scrollBy({ top: dy, behavior: 'smooth' }), a.scroll);
}

(async () => {
  fs.mkdirSync(o.frames_dir, { recursive: true });
  const browser = await chromium.launch({ executablePath: exe, headless: true,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: o.width || 1920, height: o.height || 1080 }, deviceScaleFactor: 1 });
  await page.goto(`${o.url}/#${o.view}`, { waitUntil: 'load' });
  await page.waitForTimeout((o.warmup || 6) * 1000);
  if (o.wait_signal) {
    const t0 = Date.now();
    while (await page.getByText('NO SIGNAL', { exact: true }).count() > 1) {
      if (Date.now() - t0 > 60000) { console.error('camera tiles show NO SIGNAL'); await browser.close(); process.exit(3); }
      await page.waitForTimeout(2000);
    }
  }
  await page.mouse.move(1, (o.height || 1080) - 1);

  const cdp = await page.context().newCDPSession(page);
  const times = [];
  let t0 = null;
  cdp.on('Page.screencastFrame', async (f) => {
    const now = Date.now() / 1000;
    if (t0 === null) t0 = now;
    const n = times.length;
    fs.writeFileSync(path.join(o.frames_dir, String(n).padStart(6, '0') + '.jpg'), Buffer.from(f.data, 'base64'));
    times.push((now - t0).toFixed(3));
    try { await cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }); } catch (e) {}
  });
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 92, maxWidth: o.width || 1920, maxHeight: o.height || 1080 });
  const start = Date.now();
  for (const a of (o.actions || []).slice().sort((x, y) => x.at - y.at)) {
    const wait = start + a.at * 1000 - Date.now();
    if (wait > 0) await page.waitForTimeout(wait);
    await act(page, a).catch(e => console.error('action failed', JSON.stringify(a), e.message));
  }
  const rest = start + o.duration * 1000 - Date.now();
  if (rest > 0) await page.waitForTimeout(rest);
  await cdp.send('Page.stopScreencast');
  fs.writeFileSync(path.join(o.frames_dir, 'times.txt'), times.join('\n') + '\n');
  console.log(`frames ${times.length}`);
  await browser.close();
})().catch(e => { console.error('ERR', e.message); process.exit(1); });
