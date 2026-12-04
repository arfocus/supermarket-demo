// Installs a layout JSON into the signed-in Foxglove Studio desktop account.
//
// Usage: DISPLAY=:99 node foxglove_layout.cjs "foxglove/Ep1 Scout.json"
// The layout name is the file name without .json and must be one of ALLOWED; any
// other name is refused. A personal layout with exactly that name is deleted first;
// no other layout is touched. The file is then
// imported through Layouts > Add > Import Personal Layout, with the page's file
// picker answered by this script. The app's colour scheme is also set to Dark.
const fs = require('fs');
const path = require('path');
const { _electron } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const file = path.resolve(process.argv[2]);
const name = path.basename(file, '.json');
// The only layout names this script may delete and re-import.
const ALLOWED = ['Ep1 Scout'];
if (!ALLOWED.includes(name)) {
  console.error(`refusing: layout name "${name}" is not one of ${JSON.stringify(ALLOWED)}`);
  process.exit(2);
}
const text = fs.readFileSync(file, 'utf8');
JSON.parse(text);   // fail early on a broken file
let app = null;

async function appWindow(pred, timeoutMs = 60000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const w = app.windows().find(w => pred(w.url()));
    if (w) return w;
    await new Promise(r => setTimeout(r, 300));
  }
  throw new Error('window not found');
}

async function main() {
  app = await _electron.launch({ executablePath: process.env.FOXGLOVE_EXE || '/opt/Foxglove/foxglove-studio',
    args: ['--no-sandbox', '--ignore-gpu-blocklist', '--use-gl=angle', '--use-angle=swiftshader',
           '--enable-unsafe-swiftshader'], timeout: 90000 });
  await app.firstWindow();
  const w = await appWindow(u => u.includes('app.html'));
  await w.waitForLoadState();

  // Colour scheme: account menu (tab bar avatar) > Settings opens a Settings tab.
  const bar = await appWindow(u => u.includes('tab-bar'));
  const { width } = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].getBounds());
  await w.getByText('Layouts', { exact: true }).first().waitFor({ timeout: 60000 });
  for (let i = 0; ; i++) {
    await bar.mouse.click(width - 126, 20);
    try { await w.getByText('Settings', { exact: true }).click({ timeout: 3000 }); break; }
    catch (e) { if (i === 5) throw e; await w.waitForTimeout(2000); }
  }
  const settings = await appWindow(u => u.includes('/settings/user/general'));
  await settings.getByText('Dark', { exact: true }).first().click({ timeout: 30000 });
  await settings.waitForTimeout(800);
  console.log('colour scheme: Dark');

  // The Settings tab is the visible one now; go to its Layouts page.
  await settings.getByText('Back to dashboard').click();
  await settings.getByText('Layouts', { exact: true }).first().click({ timeout: 30000 });
  const page = settings;
  await page.getByRole('button', { name: 'Add' }).waitFor({ timeout: 30000 });
  await page.waitForTimeout(2000);
  // Rows whose name cell is exactly the layout name (getByText exact matches whole text).
  const rows = page.getByRole('row').filter({ has: page.getByText(name, { exact: true }) });
  const n = await rows.count();
  for (let i = 0; i < n; i++) {
    await rows.first().getByRole('button').last().click();
    await page.getByRole('menuitem', { name: 'Delete' }).click();
    // The confirmation names the layout; cancel unless it is exactly ours.
    const dialog = page.getByRole('dialog');
    if (!(await dialog.innerText()).includes(`Delete “${name}”?`)) {
      await dialog.getByRole('button', { name: 'Cancel' }).click();
      throw new Error('delete confirmation names another layout');
    }
    await dialog.getByRole('button', { name: 'Delete' }).click();
    await page.waitForTimeout(1500);
    console.log(`deleted old "${name}"`);
  }

  await page.evaluate(({ text, fname }) => {
    window.showOpenFilePicker = async () => [{ kind: 'file', name: fname,
      getFile: async () => new File([text], fname, { type: 'application/json' }) }];
  }, { text, fname: path.basename(file) });
  await page.getByRole('button', { name: 'Add' }).click();
  await page.getByText('Import Personal Layout').click();
  await page.getByText(name, { exact: true }).first().waitFor({ timeout: 15000 });
  await page.waitForTimeout(3000);   // let the account sync finish
  console.log(`imported "${name}"`);
}

main().then(() => { app.process().kill('SIGKILL'); process.exit(0); })
  .catch(e => { console.error('ERR', e.message); try { app.process().kill('SIGKILL'); } catch (x) {} process.exit(1); });
