// Run with Node.js, Playwright and Chrome. Uses only local mock data.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

async function swipe(page, selector, distance) {
  const row = await page.locator(selector).first().boundingBox();
  const x = row.x + row.width * 0.82;
  const y = row.y + row.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - distance, y, {steps: 8});
  await page.mouse.up();
  await page.waitForTimeout(320);
}

async function run(browser) {
  const page = await browser.newPage({viewport: {width: 780, height: 360}, hasTouch: true});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    const pcs = ['a', 'b'].map((letter, i) => ({
      peerId: letter.repeat(64), label: '测试电脑', addr: '192.168.1.' + (i + 1)
    }));
    window.epoch = Math.floor(Date.now() / 1000);
    window.calls = [];
    window.Deck = {
      ready: () => true,
      peers: () => JSON.stringify(pcs),
      pollSince: () => {},
      notifyQuestion: () => {},
      notifyRequest: () => {},
      stopTone: () => {},
      completionEnabled: () => false,
      decide: () => calls.push('decision'),
      answer: () => calls.push('answer'),
      confirmOnce: () => calls.push('allow'),
      noticeKey: route => route.slice(0, 4) + route.slice(-20),
      historyCount: count => { window.unread = count; },
      saveHistory: (id, data) => { localStorage.setItem(id, data); return true; },
      readHistory: id => localStorage.getItem(id) || ''
    };
    const note = {
      id: 'e'.repeat(32), nativeQuestion: true, desktopOnly: true,
      advisory: true, text: '测试问题', expires: 0
    };
    window.sample = (i, completed = [], approval = false) => {
      const request = approval ? {id: note.id, kind: '命令', text: '测试审批', expires: epoch + 1800} : null;
      const item = {
        id: 'a'.repeat(24), turn: 'b'.repeat(24), name: '同名会话', start: epoch - 60, change: epoch,
        status: request ? 'ask' : 'run', request, hints: request ? [] : [note]
      };
      receive('state', {...pcs[i], now: epoch, metrics: {}, items: [item], completed, historyReady: true});
    };
    window.finishedEvent = (number, age) => ({
      name: '测试完成', id: 'a'.repeat(24), turn: String(number).padStart(24, '0'),
      start: epoch - age - 20, end: epoch - age
    });
  });
  await page.goto(pathToFileURL(path.join(__dirname, '../app/ui/index.html')).href);
  await page.evaluate(() => { sample(0); sample(1); });
  await page.tap('#pending');
  await page.waitForTimeout(300);
  await swipe(page, '#inboxList button', 35);
  assert.equal(await page.locator('#inboxList button').count(), 2);
  await swipe(page, '#inboxList button', 205);
  assert.deepEqual(await page.evaluate(() => requests().map(c => c.peer[0])), ['b']);
  await page.reload();
  await page.evaluate(() => { sample(0); sample(1); });
  assert.deepEqual(await page.evaluate(() => requests().map(c => c.peer[0])), ['b']);

  // A mobile request can replace a previously hidden read-only reminder.
  await page.evaluate(() => { sample(0, [], true); cancelReview(); });
  await page.tap('#pending');
  await page.waitForTimeout(300);
  await swipe(page, '#inboxList .phoneApproval', 220);
  await page.tap('#clearReminders');
  assert.deepEqual(await page.evaluate(() => [requests().length, requests()[0].status, calls]), [1, 'ask', []]);
  await page.evaluate(() => {
    back();
    sample(0);
    sample(1, [finishedEvent(1, 0), finishedEvent(2, 0)]);
  });
  await page.tap('#historyBtn');
  await page.waitForTimeout(300);
  await swipe(page, '#recentList button', 210);
  assert.equal(await page.evaluate(() => unread), 1);
  await page.tap('#clearRecent');
  await page.evaluate(() => sample(1, [finishedEvent(1, 0), finishedEvent(2, 0)]));
  assert.deepEqual(await page.evaluate(() => [unread, active, calls]), [0, 'home', []]);

  // Seed the same on-disk format as the previous version, with no online peers.
  await page.evaluate(() => {
    const id = 'a'.repeat(64);
    const old = JSON.parse(localStorage.getItem(id));
    old.at = old.first = epoch - 10000;
    old.recent = [finishedEvent(3, 7201), finishedEvent(4, 45)];
    localStorage.setItem(id, JSON.stringify(old));
  });
  await page.reload();
  assert.equal(await page.evaluate(() => unread), 1);
  await page.evaluate(() => {
    sample(0, [finishedEvent(5, 7200), finishedEvent(6, 3600)]);
    openRecent();
    Date.now = () => (epoch + 7201) * 1000;
    tick();
  });
  assert.deepEqual(await page.evaluate(() => [
    unread, active, $('historyBtn').hidden, JSON.parse(localStorage.getItem('a'.repeat(64))).recent.length
  ]), [0, 'home', true, 0]);
  assert.deepEqual(errors, []);
  console.log('PASS bell, swipe, clear, queue isolation, restart, replay and two-hour retention');
}

(async () => {
  const browser = await chromium.launch({channel: 'chrome', headless: true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
