// Screenshot a dashboard page as a demo persona:
//   node shot.js <email> <path> <out.png> [--full] [--wait=ms] [--click=text] [--scroll=text] [--right] [--scale=2] [--w=1440] [--h=900]
// Needs Node's `playwright` package with its Chromium; the dashboard is CANOPY_DASHBOARD_URL (default 127.0.0.1:5173).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

(async () => {
  const [email, route, out, ...rest] = process.argv.slice(2);
  const opt = Object.fromEntries(rest.map(a => { const [k, v] = a.replace(/^--/, '').split('='); return [k, v === undefined ? true : v]; }));
  const token = execFileSync('python3', ['-c',
    `import sys; sys.path.insert(0, ${JSON.stringify(__dirname)}); from api import login; print(login(${JSON.stringify(email)}))`]).toString().trim();
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: +(opt.w || 1440), height: +(opt.h || 900) }, deviceScaleFactor: +(opt.scale || 2) });
  await ctx.addInitScript(t => { localStorage.setItem('canopy_token', t); }, token);
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto((process.env.CANOPY_DASHBOARD_URL || 'http://127.0.0.1:5173') + route, { waitUntil: 'networkidle' });
  await page.waitForTimeout(+(opt.wait || 800));
  for (const key of Object.keys(opt).filter(k => k.startsWith('click'))) {
    const target = String(opt[key]);
    const loc = target.startsWith('css:') ? page.locator(target.slice(4)).first()
      : page.getByRole('button', { name: target, exact: false }).or(page.getByRole('tab', { name: target })).or(page.getByRole('link', { name: target })).or(page.getByText(target, { exact: true })).first();
    try { await loc.click({ timeout: 4000 }); await page.waitForTimeout(700); } catch (e) { errors.push('click failed: ' + target + ' ' + String(e).slice(0, 120)); }
  }
  if (opt.scroll) { await page.evaluate(sel => { const el = document.evaluate(`//*[contains(text(), ${JSON.stringify(sel)})]`, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue; if (el) el.scrollIntoView({ block: 'start' }); }, String(opt.scroll)); await page.waitForTimeout(400); }
  // --right: scroll what scrolls sideways (a board's columns) to its right-hand end
  if (opt.right) { await page.evaluate(() => { for (const el of document.querySelectorAll('*')) { const s = getComputedStyle(el); if ((s.overflowX === 'auto' || s.overflowX === 'scroll') && el.scrollWidth > el.clientWidth + 8) el.scrollLeft = el.scrollWidth; } }); await page.waitForTimeout(400); }
  fs.mkdirSync(path.dirname(out), { recursive: true });
  await page.screenshot({ path: out, fullPage: !!opt.full });
  if (opt.text) console.log((await page.locator('main').first().innerText().catch(() => page.locator('body').innerText())).slice(0, +(opt.text === true ? 3000 : opt.text)));
  console.log(JSON.stringify({ out, url: page.url(), title: await page.title(), errors: errors.slice(0, 5) }));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
