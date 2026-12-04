// Drives Foxglove Studio desktop for a screen capture. Started by capture_foxglove.py.
//
// argv[2] is a JSON object: {mcap, layout, tab, speed, width, height, exe}.
// Launches Foxglove through Playwright's Electron support with software WebGL,
// opens the MCAP, selects the layout, hides the sidebars and banners, clicks the
// tab and sets the playback speed, then prints READY.
// stdin commands, one per line: PLAY (press play, prints PLAYING), TIME (prints
// TIME <playback clock text>), QUIT.
// The app is killed with SIGKILL on QUIT, on stdin close and on any error.
const path = require('path');
const readline = require('readline');
const { _electron } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const opts = JSON.parse(process.argv[2]);
let app = null;

function log(...a) { process.stderr.write('[foxglove] ' + a.join(' ') + '\n'); }
function die(code) { try { app && app.process().kill('SIGKILL'); } catch (e) {} process.exit(code); }

async function viewWindow(timeoutMs) {
  // Each Foxglove tab is its own web contents; the data view has "/view" in its URL.
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const w = app.windows().find(w => w.url().includes('/view'));
    if (w) return w;
    await new Promise(r => setTimeout(r, 500));
  }
  throw new Error('no data view window');
}

async function clickIfVisible(locator) {
  if (await locator.count() && await locator.first().isVisible()) { await locator.first().click(); return true; }
  return false;
}

async function main() {
  app = await _electron.launch({
    executablePath: opts.exe || '/opt/Foxglove/foxglove-studio',
    args: ['--no-sandbox', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=swiftshader',
           '--enable-unsafe-swiftshader', path.resolve(opts.mcap)],
    timeout: 90000,
  });
  await app.firstWindow();
  await app.evaluate(({ BrowserWindow }, s) => {
    for (const w of BrowserWindow.getAllWindows()) w.setBounds({ x: 0, y: 0, width: s.width, height: s.height });
  }, { width: opts.width || 1920, height: opts.height || 1080 });
  const w = await viewWindow(90000);
  await w.waitForLoadState();
  await w.getByTestId('layout-menu-button').waitFor({ timeout: 60000 });
  await w.waitForTimeout(3000);

  // Layout: open the layout menu and pick it by name unless it is already selected.
  const current = (await w.getByTestId('layout-menu-button').innerText()).trim();
  if (current !== opts.layout) {
    await w.getByTestId('layout-menu-button').click();
    await w.waitForTimeout(800);
    await w.getByText(opts.layout, { exact: true }).last().click();
    await w.waitForTimeout(2500);
  }
  log('layout', (await w.getByTestId('layout-menu-button').innerText()).trim());

  await clickIfVisible(w.getByLabel('Hide left sidebar'));
  await clickIfVisible(w.getByLabel('Hide right sidebar'));
  // The "out of date" banner has a Close button; other notices use the same label.
  for (let i = 0; i < 3; i++) if (!await clickIfVisible(w.getByRole('button', { name: 'Close' }))) break;

  if (opts.tab) await w.getByText(opts.tab, { exact: true }).first().click();
  const speedLabel = `${opts.speed || 1}×`;
  await w.getByText(/^[0-9.]+×$/).first().click();
  await w.waitForTimeout(500);
  await w.getByRole('option', { name: speedLabel, exact: true }).or(
    w.getByRole('menuitem', { name: speedLabel, exact: true })).first().click();
  await w.mouse.move((opts.width || 1920) - 2, (opts.height || 1080) - 60);
  await w.waitForTimeout(4000);   // let panels load their first messages
  console.log('READY');

  const rl = readline.createInterface({ input: process.stdin });
  rl.on('line', async (line) => {
    const cmd = line.trim();
    if (cmd === 'PLAY') {
      await w.getByTitle('Play').first().click();
      await w.mouse.move((opts.width || 1920) - 2, (opts.height || 1080) - 60);
      console.log('PLAYING');
    } else if (cmd === 'TIME') {
      // The playback bar shows the current data time, e.g. "2026-12-03 2:03:53.014 PM -03".
      const t = await w.getByText(/^\d{4}-\d{2}-\d{2} \d{1,2}:\d{2}:\d{2}\.\d{3}/).first().innerText();
      console.log('TIME ' + t.trim());
    } else if (cmd === 'QUIT') {
      die(0);
    }
  });
  rl.on('close', () => die(0));
}

main().catch(e => { log('ERR', e.message); die(1); });
