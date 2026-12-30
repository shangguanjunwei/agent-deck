// Local Playwright checks of the embedded dashboard with mock Android bridge responses.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

async function test(browser) {
  const page = await browser.newPage({viewport: {width: 780, height: 360}, hasTouch: true});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.setDefaultTimeout(4000);
  await page.addInitScript(() => {
    const pcs = ['工作 Mac', '工作站', '小主机'].map((label, i) => ({
      label, addr: '192.168.1.' + (i + 10), system: ['macOS', 'Windows', 'Linux'][i],
      peerId: 'abc'[i].repeat(64), lastVersion: '0.13.1'
    }));
    window.polls = 0;
    window.choices = [];
    window.Deck = {
      skin: () => 'black', ready: () => true, loadTones() {}, stopTone() {}, notifyRequest() {},
      peers: () => JSON.stringify(pcs), pollSince: args => { polls++; window.lastPoll=JSON.parse(args); },
      showTrends: () => localStorage.getItem('trends') !== 'false',
      setShowTrends: on => localStorage.setItem('trends',String(on)),
      dashboard: (...stats) => { window.displayStats=stats; },
      defaultPeer: () => localStorage.getItem('default') || '',
      setDefaultPeer: id => { localStorage.setItem('default', id); return true; },
      retryStatus: () => localStorage.getItem('retry') || '{"rounds":0,"limit":30,"paused":false}',
      chooseRetry: resume => {
        const before = JSON.parse(Deck.retryStatus());
        if (before.rounds < before.limit) return false;
        choices.push(resume);
        setRetry(resume ? 0 : before.rounds, resume ? 100 : before.limit, !resume);
        return true;
      }
    };
    window.setRetry = (rounds, limit, paused = false) => {
      const state = {rounds, limit, paused};
      localStorage.setItem('retry', JSON.stringify(state));
      receive('retry', state);
    };
    window.statePC = (i, kind = 'run', extra = {}) => {
      const pc = pcs[i], now = Math.floor(Date.now()/1000);
      if (kind === 'off') return receive('state', {peerId: pc.peerId, error: 'offline'});
      const item = {id: 'd'.repeat(24), turn: 'e'.repeat(24), name: ['查看项目进度', '验证安装流程', '整理工作记录'][i],
        start: now - 121, change: now, status: kind, source: kind==='quiet'?'event':'turn'};
      if (kind === 'ask') item.request = {id: 'f'.repeat(32), kind: '命令', text: '测试审批', expires: now + 1800};
      receive('state', {...pc, now, companionVersion: '0.13.1', items: [item], metrics: {cpu: 31+i, ram: 54+i},
        relay: true, trust: 'trusted', historyReady: true, completed: [], ...extra});
    };
  });
  await page.goto(pathToFileURL(path.join(__dirname, '../app/ui/index.html')).href);
  const labels = () => page.locator('.meterHost b').allTextContents();
  const count = () => page.locator('#link').textContent();
  const cardNames = () => page.locator('.card .name').allTextContents();
  const openManagement = async () => {
    await page.tap('#setup');
    await page.tap('#openPair');
    assert.equal(await page.locator('#pcList button').count(), 3);
  };
  const choose = index => page.locator('#pcChoices button').nth(index).tap();
  const trends = () => page.locator('.trend:not([hidden]) .trendHead b').allTextContents();
  await page.evaluate(() => {statePC(0,'done',{items:[],totalSessions:10,companionVersion:'0.13.2'});statePC(1,'done');});
  assert.deepEqual(await trends(),['工作 Mac','工作站']);
  assert.deepEqual(await page.evaluate(()=>displayStats),[0,0,2,1]);
  assert.equal(await page.evaluate(()=>lastPoll.activeOnly),true);
  await page.evaluate(()=>statePC(0,'run',{refreshMs:27}));
  const width=await page.locator('.card').first().evaluate(c=>c.offsetWidth);
  assert.deepEqual(await trends(),['工作 Mac','工作站']);
  assert.equal(await page.locator('.trendHead span').first().textContent(),'刷新 27 ms');
  await page.evaluate(()=>statePC(1));
  assert.deepEqual(await trends(),['工作 Mac']);
  await page.evaluate(()=>{trendChanged-=9000;tick();});
  assert.deepEqual(await trends(),['工作站']);
  await page.evaluate(()=>statePC(2));
  assert.deepEqual(await trends(),[]);
  assert.equal(await page.locator('.card').first().evaluate(c=>c.offsetWidth),width);
  await page.evaluate(()=>{statePC(2,'off');statePC(1,'off');});
  assert.deepEqual(await trends(),['工作 Mac']);
  assert.deepEqual(await page.evaluate(()=>{
    const id='a'.repeat(64), f=frames.get(id);
    const at=f.at;
    let series=appendSample([],{cpu:120,ram:70},at-12000);
    series=appendSample(series,{cpu:50,ram:68},at-9500);
    series=appendSample(series,{cpu:-1,ram:null},at-7000,true);
    series=appendSample(series,{cpu:20,ram:65},at);
    series=appendSample(series,{cpu:24,ram:64},at);
    f.samples=series;paintTrends();
    const path=document.querySelector('.trendLine').getAttribute('d');
    return [series.length,series[0].cpu,series[2].cpu,series[2].ram,series[3].cpu,
      path.split('M').length-1,appendSample(series,{},at+61000).length,
      appendSample(series,{},at-13000).length,recentFrame(Date.now()+30000)];
  }),[4,100,0,null,24,3,1,1,false]);
  await page.tap('#setup');
  await page.tap('#scope');
  assert.equal(await page.evaluate(()=>lastPoll.activeOnly),false);
  await page.tap('#trendSwitch');
  assert.ok(await page.evaluate(()=>Array.from(frames.values()).every(f=>!f.samples.length)));
  await page.reload();
  await page.evaluate(()=>statePC(0));
  assert.deepEqual(await trends(),[]);
  await page.tap('#setup');
  await page.tap('#trendSwitch');
  await page.tap('#settings .back');
  assert.deepEqual(await trends(),['工作 Mac']);
  await page.evaluate(()=>{statePC(0,'ask');statePC(0,'unknown',{historyReady:false});});
  assert.deepEqual(await page.evaluate(()=>[active,requests().length,items[0].status]),['home',0,'refreshing']);
  await page.evaluate(()=>{
    const frame=frames.get('a'.repeat(64));
    frame.items[0].verifiedAt-=10000;
    tick();
  });
  assert.deepEqual(await cardNames(),[]);
  await page.evaluate(()=>{
    statePC(0);
    receive('state',{peerId:'a'.repeat(64),error:'busy',fault:'unavailable',transient:true});
    receive('state',{peerId:'b'.repeat(64),error:'offline',fault:'refused'});
  });
  await openManagement();
  const rows=await page.locator('#pcList button').allTextContents();
  assert.match(rows[0],/电脑暂时无法读取会话/);
  assert.match(rows[1],/连接被拒绝/);
  assert.ok(!rows[0].includes('运行中'));
  await page.locator('#pcList button').first().tap();
  assert.match(await page.locator('#pcInfo').textContent(),/电脑暂时无法读取会话/);
  await page.evaluate(()=>{statePC(0);});
  assert.ok(!(await page.locator('#pcInfo').textContent()).includes('暂时'));
  await page.evaluate(()=>show('home'));
  console.log('PASS mixed versions, filter, chart layout, rotation, sample gaps, clock rollback, settings and stale actions');
  await page.evaluate(() => { statePC(0); statePC(1); statePC(2,'off'); });
  assert.deepEqual(await labels(), ['工作 Mac', '工作站']);
  assert.equal(await count(), '已连接 2 台');
  await openManagement();
  await page.tap('#defaultPC');
  assert.equal(await page.locator('#pcChoices button').count(), 4);
  await choose(2);
  await page.tap('#computers .back');
  await page.tap('#settings .back');
  assert.deepEqual(await labels(), ['工作站']);
  assert.deepEqual(await cardNames(), ['验证安装流程']);
  await page.tap('#switchPC');
  assert.equal(await page.locator('#pcChoices button').count(), 3);
  await choose(1);
  assert.deepEqual(await labels(), ['工作 Mac']);
  assert.equal(await count(), '已连接 2 台');
  await page.evaluate(() => statePC(1, 'ask'));
  assert.deepEqual(await page.evaluate(() => [active, current.card.peer[0]]), ['review', 'b']);
  await page.evaluate(() => receive('state',{peerId:'b'.repeat(64),error:'timeout',transient:true}));
  assert.deepEqual(await page.evaluate(() => [active,requests().length,livePC('b'.repeat(64))]), ['home',0,false]);
  await page.evaluate(() => { statePC(1); statePC(2, 'off'); });
  assert.deepEqual(await labels(), ['工作 Mac']);
  await page.reload();
  await page.evaluate(() => { statePC(0); statePC(1); });
  assert.deepEqual(await labels(), ['工作站']);
  await page.evaluate(() => { frames.get('b'.repeat(64)).at -= 10000; tick(); });
  assert.equal(await count(), '已连接 1 台');
  assert.deepEqual(await labels(), ['工作 Mac']);
  assert.equal(await page.locator('#metrics.solo').count(), 1);
  await page.evaluate(() => statePC(1));
  assert.deepEqual(await labels(), ['工作站']);
  await page.mouse.move(570, 331);
  await page.mouse.down();
  await page.mouse.move(280, 331, {steps: 8});
  await page.mouse.up();
  assert.deepEqual(await labels(), ['工作 Mac', '工作站']);
  await page.evaluate(() => { statePC(1,'off'); statePC(0,'off'); setRetry(29,30); });
  assert.equal(await count(), '未连接');
  assert.deepEqual(await labels(), []);
  assert.equal(await page.locator('#home footer').isVisible(), false);
  assert.equal(await page.locator('#retryPage').isVisible(), false);
  await page.waitForTimeout(320);
  await page.evaluate(() => setRetry(30,30));
  assert.equal(await page.locator('#retryPage').isVisible(), true);
  assert.equal(await page.evaluate(() => { const previous = polls; poll(); return polls === previous; }), true);
  await page.tap('#moreRetry');
  assert.deepEqual(await page.evaluate(() => [active, retryState.limit, retryState.rounds]), ['home',100,0]);
  await page.evaluate(() => setRetry(99,100));
  assert.equal(await page.locator('#retryPage').isVisible(), false);
  await page.evaluate(() => setRetry(100,100));
  assert.match(await page.locator('#retrySummary').textContent(), /100/);
  await page.tap('#pauseRetry');
  assert.deepEqual(await page.evaluate(() => choices), [true,false]);
  await page.reload();
  assert.equal(await page.locator('#resumeRetry').isVisible(), true);
  assert.equal(await page.evaluate(() => polls), 0);
  await page.tap('#resumeRetry');
  await page.evaluate(() => { setRetry(0,30); statePC(2); });
  assert.deepEqual(await labels(), ['小主机']);
  await openManagement();
  await page.tap('#defaultPC');
  await choose(0);
  assert.equal(await page.evaluate(() => localStorage.getItem('default')), '');
  await page.evaluate(() => { show('home');statePC(0,'done');statePC(1);selectComputer('a'.repeat(64),false); });
  assert.equal(await page.locator('#showOtherPCs').isVisible(),true);
  await page.tap('#showOtherPCs');
  assert.ok((await cardNames()).includes('验证安装流程'));
  await page.evaluate(() => receive('state',{peerId:'b'.repeat(64),error:'timeout',transient:true}));
  assert.ok((await cardNames()).includes('验证安装流程'));
  assert.equal(await page.locator('.card.refreshing').count(),1);
  await page.evaluate(() => { frames.get('b'.repeat(64)).at-=10000;tick(); });
  assert.ok(!(await cardNames()).includes('验证安装流程'));
  await page.evaluate(() => statePC(1,'quiet'));
  assert.equal(await page.locator('.card.quiet').count(),1);
  await page.evaluate(() => statePC(1,'done'));
  assert.ok(!(await cardNames()).includes('验证安装流程'));
  assert.deepEqual(errors, []);
  console.log('PASS online filtering, desktop selection, cross-PC approval, fallback, swipe and retry prompts');
}

(async () => {
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try { await test(browser); } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode=1; });
