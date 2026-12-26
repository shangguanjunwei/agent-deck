// Run with Node.js, Playwright and Chrome. All machine data is synthetic.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

async function run(browser) {
  const page = await browser.newPage({viewport: {width: 780, height: 360}, hasTouch: true});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(4000);
  await page.addInitScript(() => {
    // The native cache follows the certificate, not the label or list position.
    const pcs = ['macOS', 'Windows', 'Linux'].map((system, i) => ({
      peerId: 'abc'[i].repeat(64), label: '同名工作站', addr: '192.168.1.' + (i + 1), system
    }));
    window.Deck = {
      ready: () => true, appVersion: () => '9.8.7', loadTones() {}, pollSince() {},
      peers: () => JSON.stringify(pcs.map(p => ({...p, lastVersion: localStorage.getItem(p.peerId)}))),
      rename: (id, label) => { pcs.find(p => p.peerId === id).label = label; },
      remove: id => { localStorage.removeItem(id); pcs.splice(pcs.findIndex(p => p.peerId === id), 1); }
    };
    window.reportPC = (i, companionVersion) => {
      const peerId = pcs[i].peerId;
      if (companionVersion === false) return receive('state', {peerId, error: 'offline'});
      if (companionVersion) localStorage.setItem(peerId, companionVersion);
      receive('state', {peerId, items: [], metrics: {}, now: Math.floor(Date.now()/1000),
        relay: i === 0, trust: 'trusted', version: 13, companionVersion});
    };
  });
  await page.goto(pathToFileURL(path.join(__dirname, '../app/ui/index.html')).href);
  const labels = () => page.locator('#pcList .pcVersion').allTextContents();
  await page.tap('#setup');
  assert.equal(await page.locator('#appVersion').textContent(), '手机端 v9.8.7');
  await page.tap('#openPair');
  assert.deepEqual(await labels(), ['版本未知', '版本未知', '版本未知']);
  await page.evaluate(() => { reportPC(0, '0.13'); reportPC(1, '0.13.1'); reportPC(2); });
  assert.deepEqual(await labels(), ['电脑端 v0.13', '电脑端 v0.13.1', '未上报版本']);
  await page.locator('#pcList button').nth(1).tap();
  assert.equal(await page.locator('#pcVersion').textContent(), '电脑端 v0.13.1');
  await page.evaluate(() => reportPC(1, '0.14.0-rc.1'));
  assert.equal(await page.locator('#pcVersion').textContent(), '电脑端 v0.14.0-rc.1');
  await page.fill('#nickname', '名称很长'.repeat(6));
  await page.tap('#rename');
  await page.evaluate(() => {
    reportPC(0, false);
    frames.get('b'.repeat(64)).at -= 10000;
    tick();
  });
  assert.deepEqual(await labels(), ['上次 v0.13', '上次 v0.14.0-rc.1', '未上报版本']);
  await page.evaluate(() => { reportPC(1, '0.14.0'); reportPC(0, '0.13.1'); });
  assert.deepEqual(await labels(), ['电脑端 v0.13.1', '电脑端 v0.14.0', '未上报版本']);
  await page.waitForTimeout(300);
  for (const [width, height] of [[568, 320], [780, 360], [1024, 600]]) {
    await page.setViewportSize({width, height});
    assert.ok(await page.locator('#pcList button').evaluateAll(rows => rows.every(row => {
      const badge = row.querySelector('.pcVersion');
      return badge.scrollWidth <= badge.clientWidth && row.scrollWidth <= row.clientWidth &&
        row.querySelector('div').getBoundingClientRect().right <= badge.getBoundingClientRect().left &&
        badge.getBoundingClientRect().right <= row.querySelector('small').getBoundingClientRect().left;
    })));
  }
  // A restart without a new poll must never promote cached versions to live.
  await page.reload();
  await page.evaluate(() => computers());
  assert.deepEqual(await labels(), ['上次 v0.13.1', '上次 v0.14.0', '版本未知']);
  await page.evaluate(() => { reportPC(0); reportPC(1, '0.14.1'); });
  assert.deepEqual(await labels(), ['未上报版本', '电脑端 v0.14.1', '版本未知']);
  await page.locator('#pcList button').first().tap();
  await page.tap('#removePC');
  await page.tap('#removeNow');
  assert.deepEqual(await labels(), ['电脑端 v0.14.1', '版本未知']);
  assert.deepEqual(errors, []);
  console.log('PASS phone and companion releases, same-name PCs, version changes, stale and offline cache, restart, removal, layout');
}

(async () => {
  const browser = await chromium.launch({channel: 'chrome', headless: true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
