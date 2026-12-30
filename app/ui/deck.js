'use strict';
const $=id=>document.getElementById(id),app=window.Deck;
const secret=location.hash.slice(1);
if(!app&&secret)history.replaceState(null,'',location.pathname);
const statusName={failed:'执行失败',reply:'待回复',run:'运行中',done:'已完成',stop:'已中断',ask:'待审批',quiet:'待核实',unknown:'未知'};
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
const now=()=>Math.floor(Date.now()/1000)+offset;
const fresh=()=>online&&data&&recentFrame(lastFrame)&&!document.hidden;
let active='home',data=null,busy=false,online=false,offset=0,lastFrame=0,toastTimer;
let powerReturn='home';
let runningOnly=true,pairReturn='home',reviewReturn='home';
let showTrends=!!app&&(!app.showTrends||app.showTrends());
let page=0,total=1,items=[],cardsKey='',drag=null,upSwipes=[],blockClicks=0,settling=0;
let current=null,submitting='',armTimer=0,reviewTouch=null;
let retryState={rounds:0,limit:30,paused:false};
const notices=new Map();
const dismissedReminders=new Map();
let tones=[],toneId='default',toneMode='both',customTitle='',toneListKey='',locateTone=false;
let toneScope='request';
const storedTones={request:{mode:'both',id:'default',name:'系统默认',volume:100},finish:{mode:'sound',id:'default',name:'系统默认',volume:100}};
const modeNames={off:'关闭提醒',both:'铃声和振动',sound:'仅铃声',vibrate:'仅振动'};
const skins=Array.from(document.querySelectorAll('[data-skin]'));
function applySkin(name,save){
  const skin=skins.some(el=>el.dataset.skin===name)?name:'mint';
  document.documentElement.dataset.theme=skin;
  skins.forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.skin===skin)));
  if(!save)return;
  if(app&&app.setSkin)app.setSkin(skin);
  if(!app)try{localStorage.setItem('deck-theme',skin);}catch(_){}
}
skins.forEach(el=>el.onclick=()=>applySkin(el.dataset.skin,true));
let initialSkin='mint';
if(app&&app.skin)initialSkin=app.skin();
if(!app)try{initialSkin=localStorage.getItem('deck-theme');}catch(_){}
applySkin(initialSkin,false);
let volumeTimer=0;
function volumeDisplay(level){
  const n=clamp(Math.round(level),0,100);
  $('volume').value=String(n);
  $('volume').style.setProperty('--level',n+'%');
  $('volumeValue').textContent=n+'%';
  $('volume').setAttribute('aria-valuetext',n+'%');
}
function setLevel(level,save){
  storedTones[toneScope].volume=level;
  if(toneScope==='finish')app.setFinishVolume(level,save);else app.setAlertVolume(level,save);
}
function saveVolume(){
  clearTimeout(volumeTimer);volumeTimer=0;
  setLevel(Number($('volume').value),true);
}
$('volume').oninput=()=>{
  const n=Number($('volume').value);
  volumeDisplay(n);setLevel(n,false);
  clearTimeout(volumeTimer);volumeTimer=setTimeout(saveVolume,200);
};
$('volume').onchange=saveVolume;
function toast(message){
  $('toast').textContent=message;$('toast').hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,2600);
}
function motion(el,name){
  el.classList.remove('enter','return','change');
  void el.offsetWidth;
  el.classList.add(name);
}
function report(){
  if(!app||!app.page)return;
  const value=active==='home'?'home-'+(page+1):active==='sound'&&$('toneScroll').scrollTop>0?
    'sound-'+Math.round($('toneScroll').scrollTop):active==='review'&&current?
    (current.card.request.desktopOnly?'desktop-':current.proof||current.rejecting?'confirm-':'review-')+(current.index+1):active;
  if(report.last!==value){report.last=value;app.page(value);}
}
function show(screen,reverse=false){
  if(active===screen)return;
  if(drag)cancelDrag();
  upSwipes=[];
  if(active==='sound'&&app){if(volumeTimer)saveVolume();app.stopTone();}
  if(active==='pair')$('code').value='';
  if(document.activeElement)document.activeElement.blur();
  $('toast').hidden=true;
  $(active).hidden=true;active=screen;
  $(active).hidden=false;
  motion($(active),reverse?'return':'enter');
  if(active==='home'){position(false);paintHome();}
  if(active==='finished')syncFinishSweep();
  report();
}
function back(){
  if(active==='retryPage')return;
  if(capacityUI.back())return;
  if(active==='battery'){returnTo(powerReturn);return;}
  if(active==='review'){cancelReview();return;}
  if(active==='question'){laterQuestion();return;}
  if(active==='finished'){closeFinish();return;}
  if(active==='pcPicker'){returnTo(choosingDefault?'computers':'home');return;}
  if(active==='computers'){openSettings(true);return;}
  if(active==='linklog'){manage(managing,true);return;}
  if(active==='manage'){computers(true);return;}
  if(active==='forget'){manage(managing,true);return;}
  if(active==='sound'){openSettings(true);return;}
  if(active==='pair'){
    if(pairBusy)return;
    if(!app.ready()){toast('请先连接电脑，或连续上滑三次退出');return;}
    resetProbe();returnTo(pairReturn);poll();return;
  }
  if(active==='exit'){openSettings(true);return;}
  if(active!=='home'){show('home',true);return;}
}
document.querySelectorAll('.back').forEach(b=>b.onclick=back);
function link(ok,label){
  online=ok;$('link').textContent=label;$('link').className=ok?'ok':'';
  if(active==='settings')connection();
}
// Each source has its own clock, freshness and pending requests. Never infer a route from a name.
const peers=new Map(),frames=new Map(),historyByPC=new Map();
let defaultPeer=app&&app.defaultPeer?app.defaultPeer():'';
let homePeer=defaultPeer,shownPeer='',choosingDefault=false,choicesKey='';
let managing='',probeInfo=null,changingPC='',pairBusy=false,showPCKey='';
function readPeers(){
  if(!app||!app.peers)return;
  let records;
  try{records=JSON.parse(app.peers());}catch(_){return;}
  peers.clear();
  records.forEach(p=>peers.set(p.peerId,p));
  if(!peers.has(defaultPeer))defaultPeer='';
  if(!peers.has(homePeer))homePeer=defaultPeer;
  frames.forEach((_,id)=>{if(!peers.has(id))frames.delete(id);});
}
function addressName(id){
  const p=peers.get(id);if(!p)return '电脑';
  const label=p.label||p.system||'电脑';
  const same=Array.from(peers.values()).some(other=>other.peerId!==id&&other.label===p.label);
  return same?label+' · '+p.addr.split('.').slice(-2).join('.'):label;
}
function source(c){
  const p=peers.get(c.peer);
  return p?(p.label||'电脑')+'  ·  '+p.addr:(c.computer||'');
}
function sourceLine(el,c){
  const pc=peers.get(c.peer);
  el.textContent='';el.hidden=!source(c);
  if(!pc){el.textContent=source(c);return;}
  const name=document.createElement('span'),ip=document.createElement('span');
  name.textContent=pc.label||'电脑';name.dir='auto';
  ip.textContent=' · '+pc.addr;ip.dir='ltr';
  el.appendChild(name);el.appendChild(ip);
}
function recentFrame(at){
  const age=Date.now()-at;
  return age>=0&&age<9000;
}
function isOnline(frame){
  return !!(frame&&frame.ok&&recentFrame(frame.at));
}
function livePC(id){
  if(!id)return fresh();
  const f=frames.get(id);
  return !!(fresh()&&isOnline(f)&&!f.retrying);
}
function activeCard(c){
  return ['run','ask','reply','refreshing'].includes(c.status)||
    (c.status==='quiet'&&c.source==='event'&&!!c.turn);
}
function registerFrame(x){
  if(!peers.has(x.peerId))return;
  const p=peers.get(x.peerId),id=p.peerId;
  const frame=frames.get(id)||{ok:false,at:0};
  if(x.error||!Array.isArray(x.items)||!Number.isFinite(x.now)){
    // Keep the last display only within its original freshness window. An
    // unsuccessful poll never extends that window or keeps a decision live.
    const retrying=x.transient===true&&!x.pair&&isOnline(frame);
    frames.set(id,Object.assign(frame,{ok:retrying,retrying,pair:!!x.pair,fault:x.fault,message:x.error||'数据无效'}));
    aggregate();
    if(x.pair&&peers.size===1&&!['pair','manage','computers','pcPicker','forget'].includes(active)){
      pair('请用电脑端的新配对码更新连接。',id);
    }
    return;
  }
  const delta=Math.floor(Date.now()/1000)-x.now;
  const old=new Map((frame.items||[]).map(c=>[c.id,c]));
  const incoming=x.items.map(c=>{
    const item=Object.assign({},c,{id:id+':'+c.id,peer:id,computer:addressName(id)});
    ['start','end','change'].forEach(k=>{if(c[k])item[k]=c[k]+delta;});
    const prior=old.get(item.id);
    // A partial history read can lose a turn while the desktop remains reachable.
    // Reuse only its display state, never an old approval or an extended deadline.
    if(x.historyReady===false&&item.status==='unknown'&&prior&&activeCard(prior)&&
       (!item.turn||item.turn===prior.turn)&&recentFrame(prior.verifiedAt||frame.at)){
      return Object.assign(item,{status:'refreshing',turn:prior.turn,start:prior.start,
        verifiedAt:prior.verifiedAt||frame.at,request:null,additional:[],hints:[],step:''});
    }
    if(prior&&prior.turn===item.turn&&prior.start&&item.start&&Math.abs(item.start-prior.start)<=1)item.start=prior.start;
    const all=(c.request?[c.request]:[]).concat(c.additional||[]),requests=[];
    const before=prior?[prior.request].concat(prior.additional,prior.hints).filter(Boolean):[];
    all.forEach(r=>{
      if(!/^[0-9a-f]{32}$/.test(r.id)||!Number.isFinite(r.expires)||
         (r.questions?(!Array.isArray(r.questions)||!r.questions.length):typeof r.text!=='string'))return;
      const route=id+':'+r.id,prev=before.find(old=>old.id===route);
      if(r.desktopOnly&&(r.questions||r.expires!==0))return;
      if(r.nativeQuestion&&(!r.desktopOnly||r.questions))return;
      const limit=r.desktopOnly?Number.MAX_SAFE_INTEGER:prev&&prev.deadline===r.expires?prev.expires:r.expires+delta;
      requests.push(Object.assign({},r,{id:route,deadline:r.expires,expires:limit}));
    });
    item.request=requests[0]||null;item.additional=requests.slice(1);
    // A passive desktop reminder has no phone action and never sets the card state.
    item.hints=[];
    if(Array.isArray(c.hints))c.hints.slice(0,12).forEach(r=>{
      if(!r||!r.advisory||!r.desktopOnly||r.expires!==0||r.questions||typeof r.text!=='string'||
         !/^[0-9a-f]{32}$/.test(r.id))return;
      const route=id+':'+r.id;
      if(!requests.concat(item.hints).some(x=>x.id===route))
        item.hints.push(Object.assign({},r,{id:route,expires:Number.MAX_SAFE_INTEGER,deadline:0}));
    });
    [item.request].concat(item.additional,item.hints).forEach(r=>{
      if(!r||!r.desktopOnly)return;
      const previous=before.find(v=>v.id===r.id);
      r.reminderKey=previous&&previous.reminderKey||(app.noticeKey&&app.noticeKey(r.id))||r.id;
    });
    return item;
  });
  // Discard the per-request notice only after this computer reports that it is gone.
  const liveRoutes=new Set(),reminderKeys=new Set();
  incoming.forEach(c=>{
    [c.request].concat(c.additional,c.hints).forEach(r=>{
      if(!r)return;
      liveRoutes.add(r.id);
      if(r.desktopOnly)reminderKeys.add(r.reminderKey);
    });
  });
  const hidden=dismissedReminders.get(id);
  if(hidden&&x.historyReady!==false){
    hidden.forEach(key=>{
      if(reminderKeys.has(key))return;
      hidden.delete(key);
      const history=historyByPC.get(id);
      if(history)history.dirty=true;
    });
  }
  if(x.historyReady!==false)notices.forEach((n,k)=>{
    if(k.startsWith(id+':')&&!liveRoutes.has(k)&&k!==submitting)notices.delete(k);
  });
  const version=x.companionVersion||'';
  if(version)p.lastVersion=version;
  const at=Date.now();
  const samples=showTrends?appendSample(frame.samples,x.metrics,at,!frame.ok||frame.retrying):[];
  frames.set(id,{items:incoming,metrics:x.metrics,samples,refreshMs:x.refreshMs,
    trust:x.trust,relay:x.relay,version,at,ok:true});
  collectDone(id,x,delta);
  aggregate();
}
function aggregate(){
  const liveIDs=Array.from(peers.keys()).filter(id=>isOnline(frames.get(id)));
  const single=peers.size===1&&frames.get(liveIDs[0])||{};
  const merged=[];
  liveIDs.forEach(id=>{
    const f=frames.get(id);
    for(const item of f.items){
      const c=f.retrying?Object.assign({},item,{status:activeCard(item)?'refreshing':item.status,
        request:null,additional:[],hints:[]}):item;
      c.computer=addressName(id);
      merged.push(c);
    }
  });
  const rank={ask:0,reply:1,run:2,quiet:3,refreshing:3,done:4,stop:4,failed:4,unknown:5};
  merged.sort((a,b)=>((rank[a.status]||0)-(rank[b.status]||0))||b.change-a.change||a.id.localeCompare(b.id));
  data={items:merged,trust:single.trust,relay:single.relay,liveIDs};
  offset=0;lastFrame=liveIDs.length?Math.max(...liveIDs.map(id=>frames.get(id).at)):0;
  link(liveIDs.length>0,liveIDs.length?'已连接 '+liveIDs.length+' 台':'未连接');
  updateDashboard();
  if(app&&app.counts){
    const batch=requests();
    app.counts(liveIDs.length,merged.filter(c=>c.status==='run').length,
      batch.filter(c=>!c.request.desktopOnly).length,batch.filter(c=>c.request.desktopOnly).length);
  }
  if(!liveIDs.length){
    if(current&&!submitting)closeReview();
    if(answering&&!submitting)closeQuestion();
  }
  if(active==='computers')paintPCs();
  if(active==='pcPicker')paintChoices();
  if(active==='manage')pcInfo();
  if(active==='linklog')paintLink();
  syncReviews();tick();
}
function connection(){
  $('connection').textContent=$('link').textContent;
  $('address').textContent=peers.size>1?'已配对 '+peers.size+' 台电脑  ·  局域网':app?(app.host()||'尚未配对'):'仅本机';
  $('pcCount').textContent=peers.size+' 台';
  $('trust').textContent=!app?'只读预览':!online?'请检查电脑服务和局域网':
    peers.size>1?'审批状态可在「管理电脑」中查看':
    !data||!data.relay?'只读模式':data.trust==='trusted'?'手机审批已就绪':
    ['untrusted','modified'].includes(data.trust)?'请在电脑的 Codex 中信任审批钩子':'审批钩子未就绪';
}
function buttonRow(title,subtitle,badge,action){
  const el=document.createElement('button');
  el.innerHTML='<div><b></b><span></span></div><small></small><svg><use xlink:href="#right"/></svg>';
  el.querySelector('b').textContent=title;el.querySelector('span').textContent=subtitle;
  el.querySelector('small').textContent=badge;
  el.onclick=action;return el;
}
function pcState(id){
  const f=frames.get(id);
  if(!isOnline(f))return f&&f.pair?'需配对':f?'已断开':'连接中';
  if(f.retrying)return '正在重试';
  if(!f.relay)return '只读';
  return f.trust==='trusted'?'问答与审批':'问答已开启';
}
function pcVersion(pc,frame){
  if(isOnline(frame))return frame.version?'电脑端 v'+frame.version:'未上报版本';
  return pc.lastVersion?'上次 v'+pc.lastVersion:'版本未知';
}
function paintPCs(){
  $('defaultPC').hidden=!peers.size;
  $('defaultPC').querySelector('span').textContent=defaultPeer?addressName(defaultPeer):'全部在线';
  const rows=Array.from(peers.values()).map(p=>{
    const f=frames.get(p.peerId),state=pcState(p.peerId);
    const n=isOnline(f)&&!f.retrying?f.items.filter(c=>c.status==='run').length:0;
    const note=n?n+' 运行中':faultLabel(f);
    return [p.peerId,p.label,p.system+'  ·  '+p.addr+(note?'  ·  '+note:''),state,pcVersion(p,f)];
  });
  const key=JSON.stringify(rows);
  if(key===showPCKey)return;
  showPCKey=key;$('pcList').textContent='';
  rows.forEach(r=>{
    const b=buttonRow(r[1],r[2],r[3],()=>manage(r[0]));
    const version=document.createElement('span');
    version.className='pcVersion';version.textContent=r[4];
    b.insertBefore(version,b.querySelector('small'));
    if(!isOnline(frames.get(r[0])))b.className='muted';
    $('pcList').appendChild(b);
  });
  if(!rows.length)$('pcList').textContent='还没有配对的电脑。';
}
function computers(reverse=false){
  readPeers();paintPCs();show('computers',reverse);
}
// Keep all online sources in data.items so filtering the dashboard never filters approvals.
function updateDashboard(){
  const ids=data.liveIDs;
  const next=homePeer&&ids.length?(ids.includes(homePeer)?homePeer:ids[0]):'';
  if(shownPeer!==next){
    shownPeer=next;
    page=0;
    clearTimeout(settling);
    settling=0;
  }
  $('homeBrand').hidden=ids.length>1;
  $('switchPC').hidden=ids.length<2;
  const name=shownPeer?addressName(shownPeer):'全部在线';
  $('switchPC').querySelector('span').textContent=name;
  $('switchPC').setAttribute('aria-label','切换电脑，当前显示'+name);
  metrics(shownPeer?[shownPeer]:ids);
  paintHome();
}
function selectComputer(id,save){
  if(id&&(!peers.has(id)||!save&&!isOnline(frames.get(id))))return;
  if(save){
    if(!app.setDefaultPeer||!app.setDefaultPeer(id))return;
    defaultPeer=id;
  }
  homePeer=id;
  meterGroup=0;
  if(data&&data.liveIDs)updateDashboard();
  if(save)computers(true);
  else if(active==='pcPicker')show('home',true);
  else if(active==='home'){
    motion($('viewport'),'change');
    motion($('metrics'),'change');
  }
}
function openChoices(save,reverse=false){
  choosingDefault=save;
  $('pcPickerTitle').textContent=save?'默认显示':'切换电脑';
  choicesKey='';
  paintChoices();
  $('pcChoices').scrollTop=0;
  show('pcPicker',reverse);
}
function paintChoices(){
  const ids=data&&data.liveIDs||[];
  const selected=choosingDefault?defaultPeer:shownPeer;
  const options=[['','全部在线电脑','同时显示会话和性能',ids.length+' 台在线']];
  peers.forEach(pc=>{
    const live=ids.includes(pc.peerId);
    if(choosingDefault||live)options.push([pc.peerId,pc.label,pc.system+' · '+pc.addr,live?'在线':pcState(pc.peerId)]);
  });
  const key=JSON.stringify([options,selected]);
  if(key===choicesKey)return;
  choicesKey=key;
  const list=$('pcChoices');
  list.textContent='';
  options.forEach(([id,title,subtitle,status])=>{
    const button=buttonRow(title,subtitle,status,()=>selectComputer(id,choosingDefault));
    button.setAttribute('aria-pressed',String(id===selected));
    if(id&&!ids.includes(id))button.className='muted';
    if(id===selected)button.querySelector('svg').innerHTML='<use xlink:href="#check"/>';
    list.appendChild(button);
  });
}
$('defaultPC').onclick=()=>openChoices(true);
$('switchPC').onclick=()=>openChoices(false);
// The page reads only local events for the selected computer, even while it is offline.
const linkNames={start:'应用启动',resume:'回到前台',pause:'离开前台',screen_off:'手机熄屏',screen_on:'手机亮屏',
  wifi_retry:'已请求重连 Wi-Fi',wifi_blocked:'系统未接受 Wi-Fi 重连请求',
  network:'网络变化',stalled:'刷新间隔过长',first:'连接成功',failed:'刷新失败',recovered:'恢复连接',
  last_ok:'上次成功',slow:'响应较慢',stale:'数据已过期'};
const netNames={wifi:'Wi-Fi',mobile:'移动网络',ethernet:'有线',vpn:'VPN',other:'其他网络',unknown:'网络未知',none:'无默认网络'};
const stepNames={connect:'建立连接',write:'发送请求',read:'等候响应',body:'读取响应',decode:'解析响应',tls:'安全连接'};
const errNames={timeout:'超时',refused:'连接被拒绝',route:'路由不可达',tls:'安全连接失败',certificate:'电脑证书校验失败',
  auth:'需重新配对',http:'电脑返回错误',unavailable:'电脑暂时无法读取会话',invalid:'格式异常',reset:'连接关闭',io:'通信错误'};
function faultLabel(frame){
  return frame&&Object.prototype.hasOwnProperty.call(errNames,frame.fault)?errNames[frame.fault]:'';
}
const linkSpan=ms=>ms<1000?ms+' 毫秒':ms<60000?(ms/1000).toFixed(1)+' 秒':Math.floor(ms/60000)+' 分 '+Math.floor(ms/1000%60)+' 秒';
let linkListKey='';
function paintLink(reset=false){
  const pc=peers.get(managing);
  if(!pc||!app||!app.connectionEvents)return;
  $('logPC').textContent=pc.label+' · '+pc.addr;
  const box=$('linkRows'),frame=frames.get(managing),ok=isOnline(frame)&&!frame.retrying;
  let log;
  try{log=JSON.parse(app.connectionEvents(managing))}catch(_){log={}}
  $('logStatus').textContent=(ok?'已连接':isOnline(frame)?'正在重试':'已断开')+'  ·  '+(netNames[log.n]||'网络未知');
  $('logStatus').className=ok?'good':'warn';
  $('logLast').textContent=log.ok?'最近成功 '+new Date(log.ok).toTimeString().slice(0,8)+'  ·  '+linkSpan(log.ms):'尚无成功记录';
  $('logCount').textContent=log.pending?'待同步 '+log.pending+' 条':'已同步';
  if(!reset&&box.scrollTop>2)return;
  const rows=log.events||[],key=managing+JSON.stringify(rows);
  if(key===linkListKey&&!reset)return;
  linkListKey=key;
  const list=document.createDocumentFragment();
  rows.slice().reverse().forEach(e=>{
    const date=new Date(e.t),pad=n=>('0'+n).slice(-2);
    const el=document.createElement('div');el.className='linkRow';el.setAttribute('role','listitem');
    const stamp=document.createElement('span'),action=document.createElement('b'),detail=document.createElement('div');
    stamp.textContent=pad(date.getMonth()+1)+'/'+pad(date.getDate())+'  '+date.toTimeString().slice(0,8);
    action.textContent=e.e==='sessions'?'电脑上报会话':linkNames[e.e]||'状态更新';
    if(['stale','failed','slow','stalled'].includes(e.e))action.className='warn';
    if(['recovered','first'].includes(e.e))action.className='good';
    const info=[netNames[e.n],stepNames[e.s],e.h===503?errNames.unavailable:errNames[e.c],e.h?'HTTP '+e.h:'',
      e.d!=null?linkSpan(e.d):'',e.a?'失败 '+e.a+' 次':''];
    if(e.e==='sessions'&&/^\d+\/\d+\/\d+\/\d+$/.test(e.counts)){
      const [running,waiting,uncertain,total]=e.counts.split('/');
      info.push('运行 '+running+' · 待处理 '+waiting+' · 待核实 '+uncertain+' · 共 '+total);
    }
    detail.textContent=info.filter(Boolean).join(' · ');
    if(e.r){
      const code=document.createElement('small');code.textContent='#'+e.r;
      detail.appendChild(code);
    }
    el.appendChild(stamp);el.appendChild(action);el.appendChild(detail);list.appendChild(el);
  });
  box.textContent=rows.length?'':'还没有连接记录。';box.appendChild(list);
  if(reset)box.scrollTop=0;
}
$('viewLink').onclick=()=>{show('linklog');paintLink(true)};
$('logRefresh').onclick=()=>paintLink(true);


function pcInfo(){
  $('viewLink').hidden=!(app&&app.connectionEvents);
  const pc=peers.get(managing);if(!pc)return;
  const f=frames.get(managing);
  $('pcStatus').textContent=pcState(managing);
  $('pcName').textContent=pc.label;
  $('pcVersion').textContent=pcVersion(pc,f);
  const status=faultLabel(f)||(isOnline(f)?
    (f.retrying?'正在重试':!f.relay?'状态只读':f.trust==='trusted'?'审批钩子已信任':'审批钩子未就绪'):
    f&&f.pair?'请重新配对':'请检查电脑服务');
  $('pcInfo').textContent=pc.system+'  ·  '+pc.addr+'  ·  '+status;
}
function manage(id,reverse=false){
  const p=peers.get(id);if(!p)return computers(true);
  managing=id;$('nickname').value=p.label;pcInfo();show('manage',reverse);
}
$('openPair').onclick=()=>app.peers?computers():pair();
$('addPC').onclick=()=>pair();
$('rePair').onclick=()=>pair('',managing);
$('rename').onclick=()=>{
  const n=$('nickname').value.trim();
  if(!n||/[\x00-\x1f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/.test(n))return toast('请使用可见的电脑名称');
  app.rename(managing,n);readPeers();historyDirty=true;aggregate();computers(true);
};
$('removePC').onclick=()=>{
  $('forgetName').textContent='移除「'+addressName(managing)+'」？';show('forget');
};
$('removeNow').onclick=()=>{
  app.remove(managing);readPeers();historyByPC.delete(managing);dismissedReminders.delete(managing);
  removeCompletions(new Set(recent.filter(c=>c.peer===managing)));
  notices.forEach((_,id)=>{if(id.indexOf(managing+':')===0)notices.delete(id);});
  if(!peers.size){show('computers',true);pair();}else computers(true);
  aggregate();
};
function resetProbe(){
  probeInfo=null;pairBusy=false;$('code').value='';$('codeBox').hidden=true;$('verification').hidden=true;
  $('connect').textContent='核对电脑';$('connect').disabled=false;$('ip').disabled=false;
}
function pair(message,id){
  if(active!=='pair'){
    pairReturn=['settings','computers','manage'].includes(active)?active:'home';
    changingPC=id||'';
    const known=peers.get(id);
    resetProbe();
    $('ip').value=known?known.addr:peers.size?'':app.host();
    $('pairTitle').textContent=known?'重新配对':'添加电脑';
    show('pair');
  }
  $('pairNote').textContent=message||'在电脑上启动 Agent Deck，输入它显示的局域网地址。';
}
$('ip').oninput=()=>resetProbe();
$('pairForm').onsubmit=e=>{
  e.preventDefault();
  if(pairBusy)return;
  const ip=$('ip').value.trim(),code=$('code').value;
  if(!/^\d{1,3}(\.\d{1,3}){3}$/.test(ip))return toast('请输入局域网 IPv4 地址');
  document.activeElement.blur();
  if(!probeInfo||ip!==probeInfo.addr){
    pairBusy=true;$('ip').disabled=$('connect').disabled=true;
    $('pairNote').textContent='正在核对电脑证书…';app.probe(ip);return;
  }
  if(!/^\d{8}$/.test(code))return toast('请输入 8 位配对码');
  pairBusy=true;$('ip').disabled=$('connect').disabled=true;$('code').value='';
  $('pairNote').textContent='正在连接…';app.connect(probeInfo.challenge,code);
};
function enrollment(type,x){
  if(active!=='pair')return;
  pairBusy=false;$('ip').disabled=$('connect').disabled=false;
  if(x.error){if(type==='probe'||x.error.indexOf('核对')!==-1)resetProbe();pair(x.error);return;}
  if(type==='probe'){
    if(changingPC&&changingPC!==x.fingerprint){
      resetProbe();pair('证书与原电脑不同。请核对地址，新电脑请从「添加电脑」配对。');return;
    }
    probeInfo=x;$('codeBox').hidden=false;
    $('verification').hidden=!!x.known;
    $('fingerprint').textContent=x.fingerprint.toUpperCase().match(/.{1,8}/g).join(' ');
    $('pairNote').textContent=x.known?'已核对这台电脑的证书，请输入配对码。':'核对以下指纹与电脑显示的完全一致，再输入配对码。';
    $('connect').textContent=x.known?'连接':'指纹一致，配对';
    return;
  }
  resetProbe();readPeers();historyDirty=true;frames.delete(x.peerId);page=0;aggregate();show('home',true);poll();
}
function returnTo(screen){
  if(capacityUI.restore(screen))return;
  if(screen==='battery')capacityUI.paintBadge();
  if(screen==='settings')openSettings(true);
  else if(screen==='battery')show('battery',true);
  else if(screen==='sound'){show('sound',true);app.loadTones();}
  else if(screen==='finished'&&finishCurrent)show('finished',true);
  else if(screen==='recent')openRecent(true);
  else if(screen==='inbox')openInbox(true);
  else if(screen==='computers')computers(true);
  else if(screen==='pcPicker')openChoices(choosingDefault,true);
  else if(screen==='linklog'&&peers.has(managing)){show('linklog',true);paintLink();}
  else if(screen==='manage'&&peers.has(managing))show('manage',true);
  else show('home',true);
}

function openSettings(reverse=false){
  pinState();
  if(app&&app.appVersion)$('appVersion').textContent='手机端 v'+app.appVersion();
  $('phoneMenu').hidden=!app;$('preview').hidden=!!app;
  connection();show('settings',reverse);
  if(app)app.loadTones();
}
$('setup').onclick=()=>openSettings();
// Battery state belongs to this phone. Never mix it with the active computer's metrics.
// A local battery estimate. A draft never changes the active source until saved.
const capacityUI=(()=>{
  let m=null,tab='auto',draft=null,clearTimer=0;
  const fieldButtons=[0,1,2].map(i=>$('capField'+i));
  const set=(id,t)=>{const el=$(id);if(el.textContent!==t)el.textContent=t;};
  const mah=v=>Math.round(v)+' mAh';
  const about=v=>'约 '+v+'%';
  const when=at=>{
    if(!at)return '';
    const d=new Date(at),pad=v=>('0'+v).slice(-2);
    return pad(d.getMonth()+1)+'/'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes());
  };
  function summary(){
    const n=m&&(m.manual?m.manualPct:m.autoPct);
    const el=$('healthLabel');
    if(!el.classList.contains('hasFault'))set('healthLabel',n?about(n):el.dataset.system||'未提供');
  }
  const present=v=>Number.isFinite(v)&&v>0;
  const plausible=(v,d)=>Number.isFinite(v)&&v>=d*.1&&v<=d*1.3&&d>=500&&d<=30000;
  const labels={idle:'等待充电',design:'未设置设计容量',manual:'正在用手动值',paused:'已暂停',
    low:'等待电量回升',high:'等待下次充电',sensor:'电流不可用',zero:'电流读数为零',
    anchor:'等待电量上升',sampling:'正在测量',restart:'重新采样',rejected:'本段读数异常',measured:'已记录本段'};
  function accept(data){
    if(!data||!Array.isArray(data.records)||m&&data.revision<m.revision)return;
    m=data;
    summary();
    if(active==='battery')paintBadge();
    if(active==='estimate')paint();
    if(active==='meterlog')log();
  }
  function paintBadge(){
    if(!m)return;
    const n=m.manual?m.manualPct:m.autoPct;
    let badge='去估算',detail='自动测量，或输入实测数据。';
    if(n){
      badge=about(n);
      detail=(m.manual?'手动输入':'最近 '+when(m.autoAt))+' · 满充约 '+mah(m.manual?m.manualFull:m.autoFull);
      if(n>100)detail+=' · 偏高';
      else if(!m.manual&&!m.stable)detail+=' · 波动较大';
    }else if(!m.design)detail='请先填写这块电池的设计容量。';
    else if(m.status==='sensor'||m.status==='zero'){badge='自定义';detail='电流读数不足，可输入实测数据。';}
    else if(m.paused)badge='已暂停';
    else if(m.status==='sampling'){badge='测量中';detail='电量已上升 '+m.points+' 个百分点，至少需要 '+m.span+' 个。';}
    else if(m.status==='anchor'){badge='准备中';detail='电量下次上升时开始测量。也可手动输入。';}
    set('capBadge',badge);set('capSummary',detail);
  }
  function explain(){
    if(!m.design)return '点右上角填写电池标称容量。换过电池请按新电池的标注填写。';
    if(tab==='manual'){
      if(m.manualPct>100)return '估算值超过设计容量，请核对电池规格和实测数据。';
      if(m.manualPct)return (m.inputFrom<0?'依据实测满充容量。':'从 '+m.inputFrom+'% 充至 '+m.inputTo+'%，净充入 '+mah(m.input)+'。')+(m.manual?'仅保存在本机。':'重新保存即可使用。');
      return '保存后使用手动结果，暂停自动测量。请使用电池端的实测容量。';
    }
    if(m.autoPct>100)return '估算值超过设计容量，请核对电池规格并再测几次。';
    if(m.manual)return '启用自动测量后使用自动结果。手动数据会保留。';
    if(m.paused)return '暂停期间不采样。恢复后从新的充电区间开始。';
    if(m.status==='sensor'||m.status==='zero')return '暂时读不到有效电流。可以等待读数恢复，或点「自定义」手动输入。';
    if(m.autoPct)return (m.stable?'按最近一次有效充电记录估算。':'最近几次结果波动较大，仅供参考。')+'充电时保持面板在前台，测满 '+m.span+' 个百分点后自动更新。';
    if(m.status==='high')return '下次电量在 '+(m.high-m.span-1)+'% 或以下时开始充电即可，无需刻意放电。';
    if(m.status==='low')return '电量到 5% 后准备测量。可返回面板首页。';
    if(m.status==='restart')return '采样中断或电量跳变，等待下次上升时重新计量。';
    if(m.status==='rejected')return '这段电流数据未通过校验。可继续充电，或用实测数据手动计算。';
    if(m.status==='sampling')return '保持面板在前台，可返回首页。电量连续上升至少 '+m.span+' 个百分点后估算。';
    return '充电时保持面板在前台。从电量下次上升起，连续测满 '+m.span+' 个百分点。';
  }
  function paint(){
    if(!m)return;
    const manual=tab==='manual',n=manual?m.manualPct:m.autoPct;
    const full=manual?m.manualFull:m.autoFull, useStart=m.manual||m.paused||!m.design;
    set('capDesign',m.design?mah(m.design):'未设置');
    $('tabAuto').setAttribute('aria-pressed',String(!manual));
    $('tabManual').setAttribute('aria-pressed',String(manual));
    $('autoPane').hidden=manual;$('customPane').hidden=!manual;
    set('estimateKind',manual?(m.manual?'手动 · 使用中':m.manualPct?'手动 · 已存':'手动输入'):m.autoAt?'最近 '+when(m.autoAt):'自动 · '+m.count+' 段');
    set('estimatePct',n?about(n):!m.design?'请设置':manual?'待填写':'待测量');
    $('estimatePct').classList.toggle('isNumber',!!n);
    set('estFull',n?'满充约 '+mah(full):manual?'满充容量 ÷ 设计容量':m.design?'设计容量 '+mah(m.design):'需要电池标称容量');
    set('estDetail',explain());
    if(manual)return;
    const started=m.from>=0, enough=m.points>=m.span;
    set('measureStatus',labels[m.status]||'等待测量');
    set('measureCount',enough?'已上升 '+m.points+' 个百分点':m.points+' / '+m.span+' 个百分点');
    $('pointsTrack').firstElementChild.style.transform='scaleX('+clamp(m.points/m.span,0,1)+')';
    set('measureRange',started?m.from+'% → '+m.level+'%':m.level>=0?'当前电量 '+m.level+'%':'电量未知');
    set('measureNet',started?'净充入约 '+mah(m.net):present(m.amps)?'电流幅值 '+m.amps+' mA':'尚未计量');
    set('autoSwitch',!m.design?'设置设计容量':m.manual?'启用自动测量':m.paused?'恢复测量':'暂停测量');
    $('autoSwitch').classList.toggle('startMeasure',useStart);
  }
  function commit(action,n=0,from=-1,to=-1){
    try{
      const reply=app.editEstimate(action,n,from,to);
      if(reply){accept(JSON.parse(reply));return true;}
    }catch(_){}
    toast('未能保存，请核对数据后重试');return false;
  }
  function menu(reverse=true){paint();show('estimate',reverse);}
  $('estimateOpen').onclick=()=>{
    if(!m)return;
    tab=m.manual?'manual':'auto';menu(false);
  };
  $('tabAuto').onclick=()=>{tab='auto';paint();};
  $('tabManual').onclick=()=>{tab='manual';paint();};
  $('autoSwitch').onclick=()=>{
    if(!m.design){editor('design');return;}
    commit(m.manual||m.paused?'auto':'pause');
  };
  function editor(kind){
    if(!m.design&&kind!=='restart')kind='design';
    const restart=kind==='restart',segment=kind==='segment',design=kind==='design'||restart,same=m.input>0&&(m.inputFrom>=0)===segment;
    const values=design?[m.design||'']:segment?(same?[m.inputFrom,m.inputTo,m.input]:['','','']):[same?m.input:''];
    draft={kind,values:values.map(String),index:0,replace:true};
    const names=design?['设计容量']:segment?['起始电量','结束电量','净充入量']:['实测满充'];
    set('entryTitle',restart?'重新测量':design?'设置设计容量':segment?'按充电区间计算':'输入满充容量');
    set('entryHelp',design?(m.factory?'原装电池典型容量为 '+mah(m.factory)+'。':'请按电池标注填写。')+'范围为 500 至 30000 mAh。':
      segment?'电量需上升至少 '+m.span+' 个百分点。请填电池端净充入量，勿填充电器输出量。':'请填写电池实际能充满的容量，勿填当前剩余电量或出厂容量。');
    if(restart)set('entryHelp','核对电池标称容量，换过电池可直接输入新值。下一步确认后才会清除旧数据并恢复自动测量。');
    set('entrySave',restart?'下一步':'保存');
    set('nextField',segment?'下一项':'清空');
    fieldButtons.forEach((b,i)=>{
      b.hidden=i>=names.length;if(b.hidden)return;
      b.children[0].textContent=names[i];b.children[2].textContent=segment&&i<2?'%':'mAh';
    });
    paintDraft();show('meteredit');
  }
  function check(){
    const d=draft,[a,b,c]=d.values.map(Number);
    if(d.values.some(s=>s===''))return {label:'请填写'+(d.values.length>1?'全部三项':'容量')};
    if(d.kind==='design'||d.kind==='restart')return a>=500&&a<=30000?{ok:true,label:'设计容量 '+mah(a),args:[a]}:{error:true,label:'请填写 500 至 30000 mAh'};
    const seg=d.kind==='segment';
    if(seg&&(a>100||b>100))return {error:true,label:'电量须在 0–100% 之间'};
    if(seg&&b-a<m.span)return {error:true,label:'电量需上升至少 '+m.span+' 个百分点'};
    const full=seg?c*100/(b-a):a;
    if(!plausible(full,m.design))return {error:true,label:'结果超出合理范围，请核对数据'};
    const pct=Math.round(100*full/m.design);
    return {ok:true,label:about(pct)+' · 满充 '+mah(full)+(pct>100?'，请核对':''),args:seg?[c,a,b]:[a]};
  }
  function paintDraft(){
    const d=draft;
    fieldButtons.forEach((b,i)=>{
      if(b.hidden)return;
      b.setAttribute('aria-pressed',String(i===d.index));
      b.children[1].textContent=d.values[i]||'—';
    });
    const r=check();
    $('entrySave').disabled=!r.ok;
    set('entryResult',r.label);
    $('entryResult').classList.toggle('invalid',!!r.error);
  }
  function select(i){draft.index=i;draft.replace=true;paintDraft();}
  function type(key){
    if(active!=='meteredit'||!draft)return;
    const d=draft,i=d.index;
    if(key==='next'&&d.values.length>1){select((i+1)%d.values.length);return;}
    let value=d.values[i];
    if(key==='erase')value=value.slice(0,-1);
    else if(key==='next')value='';
    else if(/^[0-9]$/.test(key)){
      value=((d.replace?'':value)+key).replace(/^0+(?=\d)/,'');
      if(value.length>(d.kind==='segment'&&i<2?3:5))return;
    }else return;
    d.values[i]=value;d.replace=false;paintDraft();
  }
  fieldButtons.forEach((b,i)=>b.onclick=()=>select(i));
  $('restartMeter').onclick=()=>editor('restart');
  $('designEdit').onclick=()=>editor('design');
  $('manualFull').onclick=()=>editor('full');
  $('manualSegment').onclick=()=>editor('segment');
  $('capKeys').querySelectorAll('button').forEach(b=>b.onclick=()=>type(b.id==='nextField'?'next':b.id==='eraseField'?'erase':b.textContent));
  document.addEventListener('keydown',e=>{
    if(active!=='meteredit'||e.ctrlKey||e.altKey||e.metaKey)return;
    const key=e.key==='Backspace'?'erase':e.key==='ArrowDown'?'next':e.key;
    if(key==='erase'||key==='next'||/^[0-9]$/.test(key)){e.preventDefault();type(key);}
  });
  $('entrySave').onclick=()=>{
    if(active!=='meteredit'||!draft)return;
    const r=check();
    if(!r.ok)return;
    if(draft.kind==='restart'){askReset(true);return;}
    if(!commit(draft.kind,...r.args))return;
    if(draft.kind!=='design')tab='manual';
    draft=null;menu();
  };
  function log(){
    const rows=$('capRows'),pad=v=>('0'+v).slice(-2);
    rows.hidden=!m.records.length;$('logEmpty').hidden=!rows.hidden;
    $('clearLog').disabled=!m.records.length&&!m.input&&m.from<0;
    const key=JSON.stringify([m.design,m.records]);
    if(key===log.previous)return;
    log.previous=key;rows.textContent='';
    m.records.forEach(v=>{
      const row=document.createElement('div'),date=new Date(v.at),full=v.mah*100/(v.to-v.from);
      row.className='logGrid';
      [pad(date.getMonth()+1)+'/'+pad(date.getDate())+' '+pad(date.getHours())+':'+pad(date.getMinutes()),
        v.from+'% → '+v.to+'%',mah(v.mah),mah(full),plausible(full,m.design)?about(Math.round(full*100/m.design)):'需核对'].forEach(text=>{
          const el=document.createElement('span');el.textContent=text;row.appendChild(el);
        });
      rows.appendChild(row);
    });
  }
  $('openLog').onclick=()=>{log();show('meterlog');};
  function askReset(restart){
    clearTimeout(clearTimer);
    $('resetMeter').disabled=true;
    $('resetMeter').classList.toggle('restart',restart);
    set('capClearTitle',restart?'重新测量':'清除估算数据');
    set('clearHeading',restart?'清除旧数据并重新测量？':'清除本机的电池估算数据？');
    set('clearHelp',restart?'将按 '+mah(Number(draft.values[0]))+' 重新自动测量。原有充电记录、手动值和当前未完成的采样会一起清除。电脑配对及其他设置保留。':
      '将移除自动测量记录和手动输入的容量，取消本段采样。设计容量、电脑配对和其他设置都会保留。');
    set('resetMeter',restart?'确认重新测量':'确认清除');
    show('meterclear');
    clearTimer=setTimeout(()=>{if(active==='meterclear')$('resetMeter').disabled=false;},740);
  }
  function leaveReset(){
    clearTimeout(clearTimer);$('resetMeter').disabled=true;
    if(draft&&draft.kind==='restart'){paintDraft();show('meteredit',true);}
    else{log();show('meterlog',true);}
  }
  $('clearLog').onclick=()=>{draft=null;askReset(false);};
  $('resetMeter').onclick=()=>{
    if(active!=='meterclear'||$('resetMeter').disabled)return;
    const restart=draft&&draft.kind==='restart';
    if(restart?!commit('restart',Number(draft.values[0])):!commit('clear'))return;
    draft=null;tab='auto';menu();
  };
  return {
    start(){
      try{if(app&&app.estimator)accept(JSON.parse(app.estimator()));}catch(_){}
      if(!m){$('estimateOpen').disabled=true;set('capBadge','未提供');set('capSummary','本机暂未提供容量估算。');}
      paintBadge();
    },
    receive:accept,paintBadge,summary,
    back(){
      if(active==='estimate'){paintBadge();show('battery',true);}
      else if(active==='meteredit'||active==='meterlog'){draft=null;menu();}
      else if(active==='meterclear')leaveReset();
      else return false;
      return true;
    },
    restore(screen){
      if(screen==='estimate')menu();
      else if(screen==='meteredit'&&draft){paintDraft();show('meteredit',true);}
      else if(screen==='meterclear')leaveReset();
      else if(screen==='meterlog'){log();show('meterlog',true);}
      else return false;
      return true;
    }
  };
})();

const healthText={good:'良好',cold:'温度过低',hot:'过热',dead:'电池失效',voltage:'电压过高',failure:'电池异常',unknown:'未提供'};
const supplyText={usb:'USB',ac:'电源适配器',wireless:'无线',dock:'底座',external:'外接电源'};
function chargeDescription(r){
  if(r.present===false)return '未检测到电池';
  const input=supplyText[r.supply]||'';
  if(r.status==='full')return '已充满';
  if(r.status==='charging')return (input?input+' ':'')+'充电中';
  if(r.status==='discharging')return '使用电池';
  if(r.status==='idle')return input?'已接电 · 未充电':'未充电';
  if(r.supply==='battery')return '使用电池';
  return input?'已连接'+input:'未提供';
}
function paintBattery(r){
  if(!app||!app.battery)return;
  if(!r||typeof r!=='object')r={};
  const present=r.present!==false;
  const pct=present&&Number.isInteger(r.level)&&r.level>=0&&r.level<=100?r.level:null;
  const label=pct===null?'—':pct+'%';
  const status=chargeDescription(r);
  const health=present?(healthText[r.health]||'未提供'):'未检测到';
  const warning=present&&health!=='未提供'&&r.health!=='good';
  const charging=present&&r.status==='charging';
  const temperature=present&&Number.isInteger(r.tenths)?(r.tenths/10).toFixed(1)+' °C':'—';
  const volts=present&&Number.isInteger(r.mv)&&r.mv>0?(r.mv/1000).toFixed(2)+' V':'—';
  const hasCycles=present&&Number.isInteger(r.cycles)&&r.cycles>=0;
  $('home').classList.add('withBattery');
  $('openBattery').hidden=$('powerStatus').hidden=false;
  $('phonePercent').textContent=$('powerLevel').textContent=label;
  $('powerStatus').setAttribute('aria-label','手机电量'+(pct===null?'未知':label)+'，'+status+'，查看电池健康');
  const state=pct===null?'unknown':charging?'charging':r.status==='full'?'full':
    pct<=20?'low':r.status==='idle'&&supplyText[r.supply]?'plugged':
    r.status==='discharging'||r.supply==='battery'?'battery':'unknown';
  $('powerStatus').dataset.state=state;
  $('cellFill').style.transform='scaleX('+((pct||0)/100)+')';
  $('powerTrack').firstElementChild.style.transform='scaleX('+((pct||0)/100)+')';
  $('batteryCondition').textContent=health;
  $('powerMode').textContent=status;
  $('powerTemp').textContent=temperature;
  $('powerVolts').textContent=volts;
  $('cyclesBox').hidden=!hasCycles;
  $('powerCycles').textContent=hasCycles?r.cycles+' 次':'—';
  $('healthLabel').textContent=$('healthLabel').dataset.system=health+(temperature==='—'?'':' · '+temperature);
  $('healthLabel').classList.toggle('hasFault',warning);
  capacityUI.summary();
  $('battery').classList.toggle('hasFault',warning);
  ['powerStatus','battery'].forEach(id=>{
    $(id).classList.toggle('isCharging',charging);
    $(id).classList.toggle('lowCell',!charging&&pct!==null&&pct<=20);
    $(id).classList.toggle('noCellData',pct===null);
  });
}
function openBattery(){
  if(!app||!app.battery||!['home','settings'].includes(active))return;
  powerReturn=active;
  $('powerBack').textContent=active==='settings'?'设置':'返回';
  capacityUI.paintBadge();show('battery');
}
$('powerStatus').onclick=$('openBattery').onclick=openBattery;
$('scope').onclick=()=>{
  runningOnly=!runningOnly;
  $('scope').setAttribute('aria-checked',String(runningOnly));
  page=0;paintHome();poll();
};
$('trendSwitch').hidden=!(app&&app.peers);
$('trendSwitch').setAttribute('aria-checked',String(showTrends));
$('trendSwitch').onclick=()=>{
  showTrends=!showTrends;
  $('trendSwitch').setAttribute('aria-checked',String(showTrends));
  if(app&&app.setShowTrends)app.setShowTrends(showTrends);
  frames.forEach(f=>{f.samples=showTrends&&isOnline(f)?appendSample([],f.metrics,f.at):[];});
  paintHome();
};

function pinState(msg){
  if(!app||!app.pinMode)return;
  let mode=0;
  try{mode=msg&&typeof msg.mode==='number'?msg.mode:app.pinMode();}catch(_){return;}
  const pinned=mode===1||mode===2;
  $('pinApp').disabled=pinned;
  $('pinApp').setAttribute('aria-pressed',String(pinned));
  $('pinLabel').textContent=pinned?'已固定':'固定应用';
  $('home').classList.toggle('isPinned',pinned);
  $('logo').setAttribute('aria-label',pinned?'屏幕已固定':'Agent Deck');
  if(msg&&msg.error)toast(msg.error);
}
function panelFocusLost(){
  finishTouch=null;reviewTouch=null;
  if(current&&(current.proof||current.rejecting)&&!submitting){
    resetProof();
    if(live())stage(false);else closeReview();
  }
  if(active==='meterclear')back();
  if(drag)cancelDrag();
}
$('pinApp').onclick=()=>{
  if(!app||$('pinApp').disabled)return;
  show('home',true);app.pin();
};

$('exitApp').onclick=()=>app.exitApp();
$('leave').onclick=()=>app.leaveUnsecured();
function previewAudio(){
  if(toneScope==='finish')app.previewFinish();else app.previewTone();
}
function paintTones(){
  const box=$('sounds'),scroller=$('toneScroll');
  const choices=[{id:'default',name:'系统默认'}];
  if(customTitle)choices.push({id:'custom',name:customTitle});
  choices.push(...tones);
  // Keep the scroll container and all rows mounted during previews and mode changes.
  const key=JSON.stringify(choices);
  if(key!==toneListKey){
    const top=scroller.scrollTop,rows=document.createDocumentFragment();
    choices.forEach(t=>{
      const b=document.createElement('button');
      b.dataset.tone=t.id;b.textContent=t.name;
      b.onclick=()=>{
        if(toneScope==='finish')app.selectFinishTone(t.id);else app.selectTone(t.id);
        previewAudio();
      };
      rows.appendChild(b);
    });
    box.textContent='';box.appendChild(rows);
    $('toneCount').textContent=choices.length+' 个';
    scroller.scrollTop=top;toneListKey=key;
  }
  document.querySelectorAll('[data-mode]').forEach(b=>
    b.setAttribute('aria-pressed',String(b.dataset.mode===toneMode)));
  let selected=null;
  Array.from(box.children).forEach(b=>{
    const match=b.dataset.tone===toneId;
    b.setAttribute('aria-pressed',String(match));
    if(match)selected=b;
  });
  if(locateTone&&selected){
    const r=selected.getBoundingClientRect(),area=scroller.getBoundingClientRect();
    scroller.scrollTop+=r.top-area.top-(area.height-r.height)/2;
    locateTone=false;
  }
}
function applyTones(){
  const x=storedTones[toneScope];
  if(Number.isFinite(x.volume)&&!volumeTimer)volumeDisplay(x.volume);
  toneMode=x.mode;toneId=x.id;customTitle=x.custom||'';
  $('toneName').textContent=x.name;
  $('listen').querySelector('span').textContent=toneMode==='vibrate'?'试振':'试听';
  $('listen').disabled=toneMode==='off';
  document.querySelector('[data-mode="off"]').hidden=toneScope!=='finish';
  $('soundTitle').textContent=toneScope==='finish'?'任务完成提醒':'审批与提问';
  $('sound').classList.toggle('finishTone',toneScope==='finish');
  if(active==='sound')paintTones();
}
function setTones(x){
  if(x.error){if(active==='sound'||active==='settings')toast(x.error);return;}
  const which=x.scope==='finish'?'finish':'request';
  if(x.list)tones=x.list;
  if(x.id==='custom'&&storedTones[which].id!==x.id&&x.custom!==undefined&&toneScope===which)locateTone=true;
  const entry=Object.assign(storedTones[which],x);
  $(which==='finish'?'finishLabel':'toneLabel').textContent=modeNames[entry.mode]+
    (['both','sound'].includes(entry.mode)?' · '+entry.name:'');
  if(which===toneScope||x.list)applyTones();
}
function openTone(which){
  toneScope=which;locateTone=true;
  show('sound');applyTones();app.loadTones();
}
$('openSound').onclick=()=>openTone('request');
$('openFinish').onclick=()=>openTone('finish');
let scrollTimer;
$('toneScroll').addEventListener('scroll',()=>{
  clearTimeout(scrollTimer);
  scrollTimer=setTimeout(()=>{if(active==='sound')report();},160);
},{passive:true});
document.querySelectorAll('[data-mode]').forEach(b=>{
  b.onclick=()=>{if(b.dataset.mode===toneMode)return;
    if(toneScope==='finish')app.setFinishMode(b.dataset.mode);else app.setAlertMode(b.dataset.mode);};
});
$('chooseFile').onclick=()=>toneScope==='finish'?app.pickFinishAudio():app.pickAudio();
$('listen').onclick=previewAudio;
function elapsed(n){
  n=Math.max(0,n);const pad=x=>('0'+x).slice(-2);
  return (n>=3600?Math.floor(n/3600)+':':'')+pad(Math.floor(n/60)%60)+':'+pad(n%60);
}
function stamp(t){
  if(!t)return '—';
  const d=new Date(t*1000);
  return (d.getMonth()+1)+' 月 '+d.getDate()+' 日  '+d.toTimeString().slice(0,5);
}
function duration(c){
  // Elapsed time belongs to the whole turn, including any time spent waiting.
  if(['run','reply','ask'].includes(c.status))
    return ['用时',Number.isFinite(c.start)&&c.start>0?elapsed(now()-c.start):'—','clock'];
  if(c.start&&c.end&&c.end>=c.start)return ['用时',elapsed(c.end-c.start),'clock'];
  return ['',stamp(c.end||c.change),'note'];
}
function remainingHint(c){
  const r=c.request;
  return r&&!r.desktopOnly&&r.expires>now()?'剩 '+elapsed(r.expires-now()):'';
}
function cardSource(c){
  const p=peers.get(c.peer);
  let label=p&&(p.label||p.system)||c.computer||data.computer||'本机';
  let addr=p&&p.addr;
  if(!addr&&app&&app.host&&!c.peer)addr=app.host();
  if(!addr&&!app)addr=location.hostname;
  return [label,addr||''];
}
function makeCard(c){
  const card=document.createElement('article');
  card.className='card '+c.status;
  card.innerHTML='<div class="row cardHead"><span class="label"></span><span class="extra"></span></div>'+
    '<div class="name" dir="auto"></div><div class="duration"><span></span><time></time></div>'+
    '<div class="cardPC"><svg aria-hidden="true"><use xlink:href="#monitor"/></svg>'+
    '<div><div class="id" dir="auto"></div><div class="pcIP" dir="ltr"></div></div></div>';
  const [label,addr]=cardSource(c);
  card.querySelector('.name').textContent=c.name||'未命名会话';
  card.querySelector('.label').textContent=c.status==='refreshing'?'正在重试':statusName[c.status]||'未知';
  card.querySelector('.id').textContent=label;
  card.querySelector('.pcIP').textContent=addr;
  const extra=card.querySelector('.extra');
  if(c.request&&c.request.desktopOnly||!c.request&&c.status==='reply'){
    extra.classList.add('onPC');
    extra.innerHTML='<svg aria-hidden="true"><use xlink:href="#monitor"/></svg>';
    extra.setAttribute('role','img');
    extra.setAttribute('aria-label','在电脑端查看');
    extra.title='在电脑端查看';
  }else if(c.request){
    extra.classList.add('expiry');
    extra.textContent=remainingHint(c);
  }else{
    extra.textContent=c.status==='run'?(c.step||''):c.status==='quiet'?'等待状态更新':c.status==='failed'?'请检查电脑':'';
  }
  return card;
}
// Samples live only in this WebView. A missed interval is a gap in the chart.
const trendSpan=60000,trendRotation=8000;
let trendGroup=0,trendChanged=0,trendKey='',trendRotating=false;
function appendSample(samples,stats,at,gap=false){
  const rows=(samples||[]).filter(row=>at>=row.at&&at-row.at<=trendSpan);
  const percent=value=>Number.isFinite(value)?clamp(value,0,100):null;
  // Coalesce rapid refreshes, including a foreground change and a timer firing together.
  if(rows.length&&at-rows[rows.length-1].at<900)gap=rows.pop().gap||gap;
  rows.push({at,cpu:percent(stats&&stats.cpu),ram:percent(stats&&stats.ram),gap});
  return rows;
}
function trendTile(){
  const tile=document.createElement('section');
  tile.className='trend';
  tile.innerHTML='<div class="trendHead"><b dir="auto"></b><span></span></div>'+
    '<div class="trendSeries"><div><b>CPU</b><span></span></div></div>'+
    '<div class="trendSeries"><div><b>内存</b><span></span></div></div>'+
    '<div class="trendAxis"><span>60 秒前</span><i></i><span>现在</span></div>';
  tile.querySelectorAll('.trendSeries').forEach(row=>{
    row.insertAdjacentHTML('beforeend',
      '<svg viewBox="0 0 300 60" preserveAspectRatio="none" aria-hidden="true">'+
      '<path class="trendGrid" d="M0 30H300 M75 0V60 M150 0V60 M225 0V60"/>'+
      '<path class="trendArea"/><path class="trendLine"/><path class="trendPoint"/></svg>');
  });
  return tile;
}
function plotTrend(row,samples,metric,at){
  let line='',area='',point='',lastX=null,lastTime=0,peak=null;
  for(const sample of samples){
    if(sample[metric]==null||sample.at<at-trendSpan||sample.at>at)continue;
    const x=Math.round(300*(1-(at-sample.at)/trendSpan));
    const y=Math.round(56-52*sample[metric]/100);
    peak=Math.max(peak,sample[metric]);
    if(lastX===null||sample.gap||sample.at-lastTime>6000){
      if(lastX!==null)area+='V60Z';
      area+='M'+x+' 60V'+y;
      line+='M'+x+' '+y+'h0';
    }else{
      area+='L'+x+' '+y;
      line+='L'+x+' '+y;
    }
    lastX=x;
    lastTime=sample.at;
    point='M'+x+' '+y+'h0';
  }
  row.querySelector('.trendLine').setAttribute('d',line);
  row.querySelector('.trendArea').setAttribute('d',area?area+'V60Z':'');
  row.querySelector('.trendPoint').setAttribute('d',lastTime===at?point:'');
  return peak==null?'—':'峰值 '+Math.round(peak)+'%';
}
function drawTrend(tile,id){
  const frame=frames.get(id);
  const name=addressName(id);
  if(tile.samples===frame.samples&&tile.name===name&&tile.retrying===frame.retrying)return;
  tile.samples=frame.samples;
  tile.name=name;
  tile.retrying=frame.retrying;
  tile.querySelector('b').textContent=name;
  tile.classList.toggle('retrying',!!frame.retrying);
  const timing=tile.querySelector('.trendHead span');
  timing.textContent=frame.retrying?'正在重试':Number.isFinite(frame.refreshMs)?
    '刷新 '+(frame.refreshMs<1000?frame.refreshMs+' ms':linkSpan(frame.refreshMs)):'';
  const rows=tile.querySelectorAll('.trendSeries'),stats=frame.metrics||{};
  rows[0].querySelector('span').textContent=plotTrend(rows[0],frame.samples,'cpu',frame.at);
  const ramPeak=plotTrend(rows[1],frame.samples,'ram',frame.at);
  rows[1].querySelector('span').textContent=Number.isFinite(stats.used)&&Number.isFinite(stats.total)?
    stats.used.toFixed(1)+' / '+stats.total+' GB':ramPeak;
}
function paintTrends(){
  const root=$('trends');
  const slots=3-items.length;
  const ids=data&&data.liveIDs||[];
  const eligible=showTrends&&online&&active==='home'&&!document.hidden&&slots>0&&
    ids.length&&innerWidth>innerHeight&&$('showOtherPCs').hidden;
  const hosts=eligible?(shownPeer?[shownPeer]:ids):[];
  trendRotating=hosts.length>slots&&slots>0;
  const key=JSON.stringify([slots,hosts]);
  const changed=key!==trendKey;
  const nowMs=performance.now();
  if(changed){
    trendKey=key;trendGroup=0;trendChanged=nowMs;
    root.textContent='';
    root.hidden=!hosts.length;
    root.className='slots'+slots;
    for(let i=0;i<Math.min(slots,hosts.length);i++)root.appendChild(trendTile());
  }else if(trendRotating&&nowMs-trendChanged>=trendRotation){
    trendGroup=(trendGroup+1)%Math.ceil(hosts.length/slots);
    trendChanged=nowMs;
  }
  $('empty').hidden=!!items.length||!!hosts.length;
  const start=trendGroup*slots;
  let count=0,min=Infinity;
  Array.from(root.children).forEach((tile,index)=>{
    const id=hosts[(start+index)%hosts.length];
    tile.hidden=!id;
    if(id){
      drawTrend(tile,id);
      count++;
      min=Math.min(min,tile.samples.length);
    }
  });
  if(app&&app.dashboard){
    const scope=shownPeer?Array.from(peers.keys()).indexOf(shownPeer)+1:0;
    const cards=$('cards').querySelectorAll('.card').length;
    const key=[scope,cards,count,min].join('/');
    if(key!==paintTrends.stats){
      paintTrends.stats=key;
      app.dashboard(scope,cards,count,count?min:0);
    }
  }
}
// The dashboard uses the same live computers as the session cards and connection count.
// Reuse the same DOM nodes on refresh so numbers never displace bars or restart animations.
let metersKey='',meterGroup=0,groupChanged=0;
function meterTile(){
  const tile=document.createElement('div');
  tile.className='meterTile';tile.setAttribute('role','listitem');
  tile.innerHTML='<div class="meterHost"><b dir="auto"></b><span dir="ltr"></span></div>'+
    '<div class="metric cpu"><span>CPU</span><strong>—</strong><i aria-hidden="true"></i></div>'+
    '<div class="metric ram"><span>内存</span><span class="gb"></span><strong>—</strong><i aria-hidden="true"></i></div>';
  return tile;
}
function metrics(ids){
  const root=$('metrics');
  // A large fleet is split only after the six simultaneous slots have filled.
  const pages=Math.ceil(ids.length/6);
  if(meterGroup>=pages)meterGroup=0;
  const shown=ids.slice(6*meterGroup,6*meterGroup+6),key=JSON.stringify(shown);
  if(key!==metersKey){
    metersKey=key;groupChanged=performance.now();
    root.textContent='';
    $('home').classList.toggle('manyPC',shown.length>=2);
    $('home').classList.toggle('crowdedPC',shown.length>=3);
    root.className=['','solo','duo','trio','dense four','dense','dense'][shown.length];
    shown.forEach(()=>root.appendChild(meterTile()));
  }
  root.parentElement.hidden=!shown.length;
  root.setAttribute('aria-label','电脑性能'+(pages>1?'，第 '+(meterGroup+1)+' 组，共 '+pages+' 组':''));
  shown.forEach((id,index)=>{
    const f=id?frames.get(id):data,pc=peers.get(id),tile=root.children[index];
    const stats=f.metrics||{};
    const label=pc?(pc.label||pc.system||'电脑'):(data.computer||'本机');
    const ip=pc?pc.addr:(app&&app.host?app.host():location.hostname);
    const put=(sel,val)=>{const el=tile.querySelector(sel);if(el.textContent!==val)el.textContent=val;};
    const duplicate=shown.length>3&&shown.some(other=>other!==id&&peers.get(other).label===label);
    put('.meterHost b',duplicate&&ip?ip.split('.').slice(-2).join('.'):label);
    put('.meterHost span',ip||'');
    tile.title=label+' '+(ip||'');
    const amount=Number.isFinite(stats.used)&&Number.isFinite(stats.total)?
      stats.used.toFixed(1)+' / '+stats.total+' GB':'';
    put('.gb',amount);
    for(const name of ['cpu','ram']){
      const v=stats[name],pct=Number.isFinite(v)?clamp(Math.round(v),0,100):null;
      const meter=tile.querySelector('.'+name);
      put('.'+name+' strong',pct==null?'—':pct+'%');
      meter.querySelector('i').style.setProperty('--value',String((pct||0)/100));
    }
  });
}
function position(animate){
  const strip=$('cards');
  clearTimeout(settling);settling=0;
  // Keep a new poll from replacing the moving cards halfway through the snap.
  if(animate)settling=setTimeout(()=>{settling=0;paintHome();},305);
  strip.style.transition=animate?'transform .28s cubic-bezier(.19,.72,.21,1)':'none';
  strip.style.transform='translate3d('+(-100*page)+'%,0,0)';
  Array.from(strip.children).forEach((s,i)=>{
    s.setAttribute('aria-hidden',String(i!==page));
  });
  $('pager').hidden=total<2;
  $('home').classList.toggle('paged',total>1);
  $('page').textContent=(page+1)+' / '+total;
  $('prev').disabled=page===0;$('next').disabled=page===total-1;
  updateTimers();report();
}
function paintHome(){
  if(!data||settling||drag&&drag.area==='home')return;
  const visibleItems=shownPeer?data.items.filter(c=>c.peer===shownPeer):data.items;
  const running=visibleItems.filter(c=>c.status==='run'&&!c.request);
  // Waiting is an active state. Keep the tile even while a question is deferred.
  items=runningOnly?visibleItems.filter(activeCard):visibleItems;
  total=Math.max(1,Math.ceil(items.length/3));
  const old=page;page=clamp(page,0,total-1);
  $('counts').textContent=running.length+' 运行中'+(runningOnly?'':'    '+items.length+' 会话');
  const key=JSON.stringify(items.map(c=>[c.id,c.status,c.name,cardSource(c),c.start,c.end,c.step,c.request&&c.request.id,!!(c.request&&c.request.desktopOnly)]));
  if(cardsKey!==key){
    cardsKey=key;
    const strip=$('cards');strip.textContent='';
    let slide;
    items.forEach((c,i)=>{
      if(i%3===0){
        slide=document.createElement('div');
        slide.className='slide';
        strip.appendChild(slide);
      }
      slide.appendChild(makeCard(c));
    });
    $('empty').hidden=!!items.length;
    position(false);
  }else if(page!==old)position(false);
  pendingLabel();
  paintTrends();
  updateTimers();
}
function updateTimers(){
  if(!online)return;
  Array.from($('cards').children).forEach((slide,p)=>{
    if(Math.abs(p-page)>1)return;
    Array.from(slide.children).forEach((card,j)=>{
      const c=items[p*3+j];if(!c)return;
      const t=duration(c),el=card.querySelector('.duration');
      const mode=t[2]==='note'?'duration note':t[1].length>8?'duration long':'duration';
      if(el.className!==mode)el.className=mode;
      if(el.firstChild.textContent!==t[0])el.firstChild.textContent=t[0];
      if(el.lastChild.textContent!==t[1])el.lastChild.textContent=t[1];
      if(c.request&&!c.request.desktopOnly){
        const hint=card.querySelector('.expiry'),v=remainingHint(c);
        if(hint&&hint.textContent!==v)hint.textContent=v;
      }
    });
  });
}
function move(delta){
  if(active!=='home'||drag)return;
  page=clamp(page+delta,0,total-1);position(true);
}
$('next').onclick=()=>move(1);
$('prev').onclick=()=>move(-1);
function pendingLabel(){
  const batch=requests(),n=batch.length;
  $('pending').hidden=!n||!app||!online;
  const actions=batch.filter(c=>!c.request.desktopOnly);
  const label=!actions.length?' 提醒':actions.length===n&&actions.every(c=>!c.request.questions)?' 待确认':' 待处理';
  $('pending').querySelector('span').textContent=n+label;
  if(active==='inbox'&&!document.hidden)paintInbox(batch);
  $('resumeRetry').hidden=online||!retryState.paused;
  const elsewhere=shownPeer&&data?data.items.filter(c=>c.peer!==shownPeer&&activeCard(c)).length:0;
  $('showOtherPCs').hidden=!elsewhere||!!items.length;
  if(elsewhere&&!items.length)$('showOtherPCs').textContent='查看其他电脑的 '+elsewhere+' 个会话';
  if(items.length)return;
  if(!online&&(retryState.rounds||retryState.limit===100)){
    $('empty').querySelector('b').textContent=retryState.paused?'已暂停重连':'正在重新连接电脑';
    $('empty').querySelector('span').textContent='已尝试 '+retryState.rounds+' / '+retryState.limit+' 次';
    return;
  }
  $('empty').querySelector('b').textContent=!online?'等待连接电脑':n?'有 '+n+' 项待处理':
    shownPeer&&runningOnly?'这台电脑暂无运行中的会话':runningOnly?'暂无运行中的会话':'暂无本地会话';
  $('empty').querySelector('span').textContent=!online?'请检查电脑服务和局域网连接':
    elsewhere?'':n&&app?'点上方铃铛继续处理':'新会话运行时会自动显示在这里';
}
$('showOtherPCs').onclick=()=>selectComputer('',false);

// A notification is tied to the individual request, never to the order of the sessions.
let sequence=0;
function pendingCards(){
  const result=[];
  if(!data)return result;
  data.items.forEach(c=>{
    if(!livePC(c.peer))return;
    if(c.request)result.push(c);
    (c.additional||[]).concat(c.hints||[]).forEach(r=>result.push(Object.assign({},c,{request:r,status:r.questions||r.nativeQuestion?'reply':'ask'})));
  });
  return result;
}
function requests(){
  const list=pendingCards().filter(c=>['ask','reply'].includes(c.status)&&c.request.expires>now()&&
    (c.request.desktopOnly?!reminderHidden(c):!(notices.get(c.request.id)||{}).sent));
  const order=c=>(notices.get(c.request.id)||{}).sequence||Number.MAX_SAFE_INTEGER;
  return list.sort((a,b)=>Number(!!a.request.advisory)-Number(!!b.request.advisory)||
    a.request.expires-b.request.expires||order(a)-order(b));
}
function reminderHidden(c){
  const hidden=dismissedReminders.get(c.peer);
  return !!hidden&&hidden.has(c.request.reminderKey||c.request.id);
}
function sameRequest(c){
  const r=c.request;
  return pendingCards().some(x=>x.status===(r.nativeQuestion?'reply':'ask')&&!!x.request.nativeQuestion===!!r.nativeQuestion&&x.id===c.id&&x.turn===c.turn&&x.name===c.name&&
    x.request.id===r.id&&!!x.request.desktopOnly===!!r.desktopOnly&&
    !!x.request.nativeTerminal===!!r.nativeTerminal&&!!x.request.cancelTurn===!!r.cancelTurn&&x.request.kind===r.kind&&x.request.text===r.text&&x.request.expires===r.expires);
}
function live(){
  return !!(app&&active==='review'&&current&&!submitting&&livePC(current.card.peer)&&
    current.card.request.expires>now()&&sameRequest(current.card));
}
function resetProof(){
  clearTimeout(armTimer);
  if(current&&current.proof){current.proof='';app.cancelApproval();}
  if(current)current.rejecting=false;
  $('confirm').disabled=true;
}
function closeReview(){
  resetProof();current=null;reviewTouch=null;
  if(active!=='review')return;
  returnTo(reviewReturn);
  $('requestName').textContent=$('requestBody').textContent='';
}
function pauseApproval(){
  if(current&&!submitting)closeReview();
  if(answering&&!submitting)closeQuestion();
  if(drag)cancelDrag();
}
function cancelReview(){
  if(!current||submitting)return;
  if(current.proof||current.rejecting){
    resetProof();
    if(live())stage(false);else closeReview();
    return;
  }
  const n=notices.get(current.card.request.id);
  if(n){n.later=true;n.deferred=performance.now();}
  closeReview();syncReviews();
}
// One event per completed turn and per computer, even if the next turn is already running.
// Acknowledgement is local to a completion, never an approval response.
// Keep seen IDs after acknowledgement so polling and reconnects do not replay them.
const recent=[],finishQueue=[];
let finishCurrent=null,finishReturn='home',answering=null,questionReturn='home';
const finishLifetime=30000,historyLifetime=2*60*60;
let finishTimer=0,finishDeadline=0,finishTouch=null;
let historyDirty=true,historyScroll=0,historyRenderCount=0;
function updateHistory(){
  const count=recent.length;
  $('historyBtn').hidden=!count;
  $('historyBadge').textContent=String(count);
  $('historyBadge').classList.toggle('many',count>99);
  $('historyBtn').setAttribute('aria-label','最近完成，'+count+' 条待确认');
  $('recentCount').textContent=count+' 条 · 保留 2 小时';
  historyDirty=true;
  if(!count){$('recentList').textContent='';historyRenderCount=0;historyScroll=0;}
  if(active==='recent'){
    if(count)paintRecent();else show('home',true);
  }
  if(app&&app.historyCount)app.historyCount(count);
}
function clearFinishClock(){
  clearTimeout(finishTimer);finishTimer=0;finishDeadline=0;
  $('autoClose').hidden=true;
  $('finishArc').classList.remove('sweep');
}
function retireFinish(){
  clearFinishClock();finishCurrent=null;finishTouch=null;
  if(reviewReturn==='finished')reviewReturn=finishReturn;
  if(questionReturn==='finished')questionReturn=finishReturn;
}
// Use the same monotonic deadline as the 30-second timer. A hidden screen may
// lose its CSS animation. Resume at the elapsed fraction on returning to it.
function syncFinishSweep(){
  const arc=$('finishArc');
  arc.classList.remove('sweep');
  if(active!=='finished'||document.hidden||!finishCurrent||!finishDeadline)return;
  void arc.getBoundingClientRect();
  const elapsedMs=clamp(finishLifetime-(finishDeadline-performance.now()),0,finishLifetime);
  arc.style.animationDuration=finishLifetime+'ms';
  arc.style.animationDelay=(-elapsedMs)+'ms';
  arc.classList.add('sweep');
}
function updateFinishClock(){
  clearTimeout(finishTimer);finishTimer=0;
  if(!finishCurrent||!finishDeadline)return;
  const left=finishDeadline-performance.now();
  if(left<=0){
    if(active==='finished'){closeFinish();return;}
    // An approval or a question may be in front. Only retire the hidden reminder.
    retireFinish();
    return;
  }
  const seconds=Math.ceil(left/1000);
  $('finishSeconds').textContent=String(seconds);
  $('autoClose').hidden=false;
  finishTimer=setTimeout(updateFinishClock,Math.max(1,Math.ceil(left-(seconds-1)*1000)));
}
function doneKey(c){return JSON.stringify([c.id,c.turn]);}
const hash24=s=>typeof s==='string'&&/^[0-9a-f]{24}$/.test(s);
const seconds=n=>Number.isSafeInteger(n)&&n>0;
const validPage=v=>Array.isArray(v)&&v.length===2&&seconds(v[0])&&hash24(v[1]);
function validDoneKey(value){
  try{const v=JSON.parse(value);return Array.isArray(v)&&v.length===2&&v.every(hash24);}
  catch(_){return false;}
}
function restoreHistory(){
  if(!app||!app.readHistory)return;
  peers.forEach((_,id)=>{
    try{
      const raw=app.readHistory(id);
      if(!raw)return;
      const h=JSON.parse(raw);
      if(!h||h.v!==1||!seconds(h.at)||!Array.isArray(h.seen)||!Array.isArray(h.running)||!Array.isArray(h.recent))return;
      const seen=new Map(h.seen.filter(v=>Array.isArray(v)&&validDoneKey(v[0])&&seconds(v[1])));
      const running=new Set(h.running.filter(validDoneKey)),keys=new Set();
      if(Array.isArray(h.dismissed))dismissedReminders.set(id,new Set(h.dismissed.filter(hash24)));
      historyByPC.set(id,{seen,running,at:h.at,saved:h.at,first:seconds(h.first)?h.first:h.at,
        page:validPage(h.page)?h.page:null,seed:!!h.seed,cold:true});
      // Never hydrate a request, an approval button or an alarm from disk.
      h.recent.forEach(v=>{
        if(!v||!hash24(v.id)||!hash24(v.turn)||!seconds(v.end)||typeof v.name!=='string'||!v.name.trim())return;
        const key=doneKey(v);
        if(keys.has(key))return;
        keys.add(key);
        recent.push({id:v.id,turn:v.turn,peer:id,computer:addressName(id),name:v.name.slice(0,160),
          start:seconds(v.start)?v.start:0,end:v.end});
      });
    }catch(_){}
  });
  recent.sort((a,b)=>b.end-a.end);
  if(!expireHistory())updateHistory();
}
function storeHistory(id){
  const h=historyByPC.get(id);
  if(!h||!app||!app.saveHistory||!peers.has(id))return;
  // The cursor and all unacknowledged events commit together, independent of
  // pairing settings. No question, command, route token or decision is saved.
  const values=recent.filter(e=>e.peer===id).map(({id,turn,name,start,end})=>({id,turn,name,start,end}));
  const dismissed=Array.from(dismissedReminders.get(id)||[]).filter(hash24);
  let ok=false;
  try{
    ok=app.saveHistory(id,JSON.stringify({v:1,at:h.at,first:h.first,page:h.page,seed:h.seed,
      seen:[...h.seen],running:[...h.running],recent:values,dismissed}));
  }catch(_){}
  h.dirty=!ok;
  if(ok)h.saved=h.at;
  $('recentTitle').textContent=Array.from(historyByPC.values()).some(p=>p.dirty)?'最近完成 · 未保存':'最近完成';
}
function historyCursors(){
  const cursors={activeOnly:runningOnly};
  historyByPC.forEach((h,id)=>{
    // Overlap catches short turns committed just after a poll, including
    // multiple completions sharing the same second.
    if(peers.has(id))cursors[id]=h.page||[Math.max(1,h.first,h.at-45),''];
  });
  return JSON.stringify(cursors);
}
function collectDone(id,x,delta){
  if(!app||x.historyReady===false||!seconds(x.now))return;
  const old=historyByPC.get(id);
  const seen=old?old.seen:new Map();
  const entries=Array.isArray(x.completed)?x.completed:x.items.filter(c=>c.status==='done');
  const page=validPage(x.completedNext)?x.completedNext:null;
  const first=old?Math.min(old.first,x.now):x.now;
  const seed=!old||old.seed,rewound=old&&old.at>x.now;
  const alerts=old&&!old.cold&&!old.page&&!rewound&&x.now-old.at<=12&&
    (!app.completionEnabled||app.completionEnabled());
  let changed=false,added=false;
  entries.forEach(c=>{
    if(!c||!c.turn||!seconds(c.end)||!c.id||typeof c.name!=='string'||!c.name)return;
    if(c.end<=x.now-historyLifetime)return;
    const key=doneKey(c);
    if(seen.has(key))return;
    if(old&&!old.running.has(key)&&c.end<Math.max(first,old.at-45))return;
    seen.set(key,c.end);added=true;
    if(!old||seed&&c.end<=first&&!old.running.has(key))return;
    if(recent.some(e=>e.peer===id&&e.id===c.id&&e.turn===c.turn))return;
    const event={peer:id,computer:addressName(id),name:c.name,id:c.id,turn:c.turn,
      end:c.end+delta,start:c.start?c.start+delta:0};
    recent.push(event);changed=true;
    if(alerts&&c.end>=x.now-30)finishQueue.push(event);
  });
  const running=new Set(x.items.filter(c=>['run','quiet','ask','reply'].includes(c.status)&&c.turn).map(doneKey));
  if(page&&old)old.running.forEach(k=>running.add(k));
  const at=page&&old?Math.min(x.now,old.at):x.now;
  seen.forEach((end,k)=>{if(end<at-90)seen.delete(k);});
  const checkpoint=!old||added||page||old.page||old.dirty||rewound||at-old.saved>=300||
    running.size!==old.running.size||Array.from(running).some(k=>!old.running.has(k));
  historyByPC.set(id,{seen,at,first,running,page,seed:!!(seed&&page),saved:old&&old.saved,
    cold:!!(page&&old&&old.cold),dirty:old&&old.dirty});
  if(checkpoint)storeHistory(id);
  if(!changed)return;
  recent.sort((a,b)=>b.end-a.end);
  updateHistory();
  if(finishCurrent)finishCount();
}
function finishCount(){
  $('finishCount').textContent=finishQueue.length?'另有 '+finishQueue.length+' 条':'';
  $('finishFoot').hidden=!finishDeadline;
  $('finishRing').classList.toggle('timed',!!finishDeadline);
}
function fitFinishName(){
  if(active!=='finished')return;
  const label=$('finishedName');
  // Fit a full desktop title on the panel before allowing vertical overflow.
  for(const size of ['','2.02em','1.84em','1.7em','1.5em','1.32em']){
    label.style.fontSize=size;
    if(label.scrollHeight<=label.clientHeight+1)break;
  }
}
function presentFinish(c,alert){
  if(!c||recent.indexOf(c)<0)return;
  clearFinishClock();finishTouch=null;
  finishCurrent=c;
  if(active!=='finished')finishReturn=active;
  if(active==='recent')historyScroll=$('recentList').scrollTop;
  $('finishedName').textContent=c.name;
  const [label,ip]=cardSource(c);
  $('finishedPC').textContent=label;
  $('finishedIP').textContent=ip;
  $('finishedTime').textContent=stamp(c.end)+' 完成';
  $('finishedDuration').textContent=c.start&&c.start<=c.end?'用时 '+elapsed(c.end-c.start):'';
  if(active!=='finished')show('finished');else motion($('finishBody'),'change');
  fitFinishName();$('finishedName').scrollTop=0;
  if(alert){
    finishDeadline=performance.now()+finishLifetime;
    syncFinishSweep();updateFinishClock();
  }
  finishCount();
  if(alert&&app.notifyFinish)app.notifyFinish();
}
function nextFinish(){
  if(!app||document.hidden||answering||current||submitting||finishCurrent||!finishQueue.length||
      ['pair','exit','forget'].includes(active))return;
  if(app.completionEnabled&&!app.completionEnabled()){finishQueue.length=0;return;}
  presentFinish(finishQueue.shift(),true);
}
// All paths remove the same completion objects, including any waiting to ring.
// Keep per-computer cursors and seen IDs so overlap during polling cannot replay them.
function removeCompletions(events){
  const changed=new Set();
  for(let i=recent.length-1;i>=0;i--){
    if(!events.has(recent[i]))continue;
    changed.add(recent[i].peer);
    recent.splice(i,1);
  }
  if(!changed.size)return false;
  for(let i=finishQueue.length-1;i>=0;i--){
    if(events.has(finishQueue[i]))finishQueue.splice(i,1);
  }
  const closing=events.has(finishCurrent)&&active==='finished';
  if(events.has(finishCurrent))retireFinish();
  if(finishCurrent)finishCount();
  changed.forEach(storeHistory);
  updateHistory();
  if(closing){
    app.stopTone();
    returnTo(finishReturn);
  }
  return true;
}
function expireHistory(){
  const cutoff=Math.floor(Date.now()/1000)-historyLifetime;
  if(!recent.length||recent[recent.length-1].end>cutoff)return false;
  return removeCompletions(new Set(recent.filter(c=>c.end<=cutoff)));
}
function closeFinish(acknowledge=false){
  if(!finishCurrent||active!=='finished')return;
  const event=finishCurrent;
  retireFinish();app.stopTone();
  if(acknowledge===true)removeCompletions(new Set([event]));
  const target=finishReturn==='recent'&&!recent.length?'home':finishReturn;
  if(!document.hidden&&finishQueue.length&&target!=='recent'&&(!app.completionEnabled||app.completionEnabled()))
    presentFinish(finishQueue.shift(),true);
  else{returnTo(target);syncReviews();}
}
function addRecentRows(n){
  const frag=document.createDocumentFragment(),until=Math.min(recent.length,historyRenderCount+n);
  while(historyRenderCount<until){
    const c=recent[historyRenderCount++];
    frag.appendChild(messageRow(c.name,source(c),stamp(c.end),()=>{
      if(active==='recent')presentFinish(c,false);
    },()=>removeCompletions(new Set([c]))));
  }
  $('recentList').appendChild(frag);
}
function paintRecent(){
  if(!historyDirty)return;
  const list=$('recentList');
  if(active==='recent')historyScroll=list.scrollTop;
  const batch=Math.max(40,historyRenderCount);
  list.textContent='';historyRenderCount=0;addRecentRows(batch);
  list.scrollTop=historyScroll;historyDirty=false;
}
$('recentList').onscroll=()=>{
  const list=$('recentList');
  if(active==='recent'&&historyRenderCount<recent.length&&list.scrollTop+list.clientHeight>=list.scrollHeight-200)addRecentRows(40);
};
function openRecent(reverse=false){
  expireHistory();
  if(!recent.length){show('home',true);return;}
  if(!reverse)historyScroll=0;
  paintRecent();show('recent',reverse);$('recentList').scrollTop=historyScroll;
}
$('closeFinish').onpointerdown=e=>{finishTouch=e.isPrimary?finishCurrent:null;};
$('closeFinish').onpointercancel=()=>{finishTouch=null;};
$('closeFinish').onclick=e=>{
  if(active!=='finished'||!finishCurrent||e.detail&&finishTouch!==finishCurrent)return;
  closeFinish(true);
};
$('historyBtn').onclick=()=>openRecent();

// The bell lists actionable requests and dismissible desktop copies separately.
// Only the latter can be cleared, and only while the exact copy is still present.
const swipeDelete=new WeakMap();
function messageRow(title,subtitle,badge,open,remove){
  const row=buttonRow(title,subtitle,badge,open);
  const face=document.createElement('div');
  face.className='messageFace';
  while(row.firstChild)face.appendChild(row.firstChild);
  row.appendChild(face);
  if(remove){
    swipeDelete.set(row,remove);
    row.classList.add('removable');
    row.setAttribute('aria-description','向左滑动删除');
  }
  return row;
}
function clearDesktopReminders(keys){
  const changed=new Set();
  requests().forEach(c=>{
    const r=c.request;
    if(!r.desktopOnly||!keys.has(r.id))return;
    if(!dismissedReminders.has(c.peer))dismissedReminders.set(c.peer,new Set());
    dismissedReminders.get(c.peer).add(r.reminderKey||r.id);
    notices.delete(r.id);
    changed.add(c.peer);
  });
  changed.forEach(storeHistory);
  if(changed.size)aggregate();
}
// Capture the visible batch at touch-down. A new arrival is never cleared by
// a finger already on the screen.
function bindClear(button,screen,snapshot,clear){
  let selection=null;
  button.onpointerdown=e=>{selection=e.isPrimary&&active===screen?snapshot():null;};
  button.onpointercancel=()=>{selection=null;};
  button.onclick=e=>{
    const batch=e.detail?selection:snapshot();
    selection=null;
    if(active===screen&&batch&&batch.size)clear(batch);
  };
}
bindClear($('clearRecent'),'recent',()=>new Set(recent),removeCompletions);
bindClear($('clearReminders'),'inbox',()=>new Set(requests().filter(c=>c.request.desktopOnly)
  .map(c=>c.request.id)),clearDesktopReminders);

let inboxKey='';
function resumePending(c){
  const item=requests().find(v=>v.id===c.id&&v.turn===c.turn&&v.request.id===c.request.id&&
    !!v.request.desktopOnly===!!c.request.desktopOnly);
  if(!item||submitting)return;
  const entry=notices.get(item.request.id);
  if(entry)entry.later=false;
  openPending(item);
}
function inboxSubtitle(c){
  const r=c.request;
  let preview='';
  if(r.questions)preview=r.questions[0].title;
  else if(r.nativeQuestion)preview=r.text.split('\n',1)[0];
  else{
    const reason=/(?:^|\n)说明  ([^\n]+)/.exec(r.text);
    if(reason&&reason[1]!=='无附加说明')preview=reason[1];
  }
  return source(c)+(preview?'  ·  '+preview.slice(0,100):'');
}
function paintInbox(batch){
  const list=$('inboxList');
  if(!batch.length){
    inboxKey='';list.textContent='';
    show('home',true);return;
  }
  const key=JSON.stringify(batch.map(c=>[c.request.id,c.turn,c.name,inboxSubtitle(c),c.request.kind,
    !!c.request.desktopOnly,!!c.request.nativeQuestion,!!c.request.questions]));
  if(inboxKey===key)return;
  inboxKey=key;
  const scroll=list.scrollTop,frag=document.createDocumentFragment();
  const copies=batch.filter(c=>c.request.desktopOnly).length;
  $('clearReminders').hidden=!copies;
  $('inboxTitle').textContent=copies===batch.length?'电脑提醒':'待处理';
  $('inboxCount').textContent=batch.length+' 项'+(copies?' · 提醒可左滑删除':'');
  batch.forEach(c=>{
    const r=c.request;
    const badge=r.desktopOnly?(r.nativeQuestion?'电脑提问':r.nativeTerminal?'终端提醒':'已交回电脑'):
      r.questions?'待回复':'待审批';
    const row=messageRow(c.name,inboxSubtitle(c),badge,()=>{
      if(active==='inbox')resumePending(c);
    },r.desktopOnly?()=>clearDesktopReminders(new Set([r.id])):null);
    if(!r.desktopOnly)row.classList.add(r.questions?'phoneQuestion':'phoneApproval');
    frag.appendChild(row);
  });
  list.textContent='';list.appendChild(frag);list.scrollTop=scroll;
}
function openInbox(reverse=false){
  const batch=requests();
  if(batch.length)show('inbox',reverse);
  paintInbox(batch);
  if(!reverse)$('inboxList').scrollTop=0;
}

// Ordinary answers are data. They never invoke the permission gate or a shell.
function validQuestion(){
  if(!answering||submitting||active!=='question'||!livePC(answering.card.peer))return false;
  const c=answering.card,r=c.request;
  return r.expires>now()&&pendingCards().some(item=>item.id===c.id&&item.status==='reply'&&item.name===c.name&&
    item.turn===c.turn&&item.request&&item.request.id===r.id&&item.request.expires===r.expires&&
    JSON.stringify(item.request.questions)===answering.schema);
}
function questionClock(){
  if(!answering)return;
  const seconds=Math.max(0,answering.card.request.expires-now());
  $('qTimer').textContent=seconds>=60?elapsed(seconds):seconds+' 秒';
  $('qQueued').textContent=requests().length>1?'另有 '+(requests().length-1)+' 项':'';
}
function questionReady(){
  if(!answering)return;
  const f=answering,s=f.draft[f.index],last=f.index===f.card.request.questions.length-1;
  $('qSubmit').textContent=submitting?'提交中…':last?'提交回答':'下一题';
  $('qSubmit').disabled=!validQuestion()||!s||!(s.index!==undefined||s.text&&s.text.trim())||performance.now()<f.ready;
  $('qPrev').disabled=$('qLater').disabled=!!submitting;
  $('freeText').disabled=!!submitting;
}
function chooseText(){
  const f=answering;
  if(!f||submitting)return;
  const prior=f.draft[f.index];
  f.draft[f.index]={text:prior&&prior.text||''};
  $('typing').hidden=false;$('options').hidden=true;$('freeText').value=f.draft[f.index].text;
  $('backToOptions').hidden=!(f.card.request.questions[f.index].options||[]).length;
  $('length').textContent=$('freeText').value.length+' / 1024';
  questionReady();
}
function drawQuestion(){
  const f=answering,q=f.card.request.questions[f.index],n=f.card.request.questions.length;
  const draft=f.draft[f.index],opts=q.options||[];
  $('qTitle').textContent=q.title;$('qTitle').scrollTop=0;
  $('qProgress').textContent=n>1?(f.index+1)+' / '+n:'';
  $('questionHeading').textContent=f.card.request.nativeTerminal?'终端提问':opts.length?'请选择':'请回复';
  $('qPrev').hidden=!f.index;$('backToOptions').hidden=true;
  $('options').hidden=false;$('typing').hidden=true;
  const box=$('options');box.textContent='';box.scrollTop=0;
  opts.forEach((option,i)=>{
    const b=document.createElement('button');
    b.innerHTML='<span></span><b dir="auto"></b><svg><use xlink:href="#check"/></svg>';
    b.firstElementChild.textContent=String(i+1);b.querySelector('b').textContent=option;
    b.setAttribute('aria-pressed',String(!!draft&&draft.index===i));
    b.onclick=()=>{
      if(f!==answering||!validQuestion()||performance.now()<f.ready)return;
      f.draft[f.index]={index:i};
      Array.from(box.children).forEach(el=>el.setAttribute('aria-pressed',String(el===b)));
      questionReady();
    };box.appendChild(b);
  });
  if(opts.length){
    const custom=document.createElement('button');
    custom.className='customOption';custom.innerHTML='<svg><use xlink:href="#compose"/></svg>自己输入';
    custom.onclick=()=>{if(f===answering&&validQuestion()){chooseText();$('freeText').focus();}};
    box.appendChild(custom);
  }
  if(!opts.length||draft&&draft.text!==undefined)chooseText();
  questionClock();questionReady();motion($('qTitle'),'change');motion($('options'),'change');
}
function openQuestion(c){
  const r=c.request;
  if(!app||!app.answer||!r.questions||!r.questions.length||!livePC(c.peer)||r.expires<=now())return;
  if(!notices.has(r.id))notices.set(r.id,{sequence:++sequence,expires:r.expires,later:false});
  const entry=notices.get(r.id);
  const schema=JSON.stringify(r.questions);
  if(schema!==entry.schema){entry.draft=[];entry.index=0;entry.schema=schema;}
  questionReturn=active;
  answering={card:c,schema,index:entry.index||0,draft:entry.draft,ready:performance.now()+340};
  show('question');
  sourceLine($('qSource'),c);$('qSession').textContent=c.name;
  drawQuestion();setTimeout(questionReady,360);
}
function closeQuestion(){
  if(!answering)return;
  const f=answering,n=notices.get(f.card.request.id);
  if(n)n.index=f.index;
  answering=null;$('freeText').blur();$('freeText').value='';$('options').textContent='';
  $('qTitle').textContent=$('qSource').textContent=$('qSession').textContent='';
  if(active==='question')returnTo(questionReturn);
}
function laterQuestion(){
  if(!answering||submitting)return;
  const n=notices.get(answering.card.request.id);
  if(n){n.later=true;n.deferred=performance.now();}
  closeQuestion();syncReviews();
}
$('qLater').onclick=laterQuestion;
$('backToOptions').onclick=()=>{
  if(!answering||submitting)return;
  answering.draft[answering.index]=null;drawQuestion();
};
$('freeText').oninput=()=>{
  if(!answering||submitting)return;
  const text=$('freeText').value;
  answering.draft[answering.index]={text};$('length').textContent=text.length+' / 1024';questionReady();
};
$('qPrev').onclick=()=>{
  if(!answering||submitting||!answering.index)return;
  answering.index--;drawQuestion();
};
$('qSubmit').onclick=()=>{
  if(!validQuestion()||$('qSubmit').disabled||performance.now()<answering.ready)return;
  const f=answering;
  if(f.index<f.card.request.questions.length-1){
    f.index++;f.ready=performance.now()+300;drawQuestion();setTimeout(questionReady,320);return;
  }
  if(f.draft.length!==f.card.request.questions.length||!f.draft.every(s=>s&&(s.index!==undefined||s.text&&s.text.trim())))return;
  submitting=f.card.request.id;
  notices.get(submitting).choice='answer';
  questionReady();app.answer(submitting,JSON.stringify(f.draft));
};
function openPending(c){
  if(current||answering||submitting||!c||!c.request)return;
  if(c.request.questions)openQuestion(c);else openReview(c);
}
function syncReviews(){
  const t=now();
  notices.forEach((v,k)=>{if(v.expires+12<=t&&k!==submitting)notices.delete(k);});
  pendingLabel();
  if(!app||document.hidden||submitting||active==='pair')return;
  const queue=requests();
  let arrived=false,asked=false;
  queue.forEach(c=>{
    const r=c.request;
    const entry=notices.get(r.id);
    if(!entry||entry.advisory&&!r.advisory||entry.desktopOnly&&!r.desktopOnly){
      notices.set(r.id,{sequence:++sequence,expires:r.expires,later:!!(r.advisory||r.silent),
        advisory:!!r.advisory,desktopOnly:!!r.desktopOnly,sent:false});
      if(r.silent||r.advisory)return;
      if(r.questions||r.nativeQuestion)asked=true;else if(!r.desktopOnly||r.terminalOnly)arrived=true;
    }else if(r.desktopOnly){
      entry.desktopOnly=true;
      entry.expires=r.expires;
      if(entry.sent&&entry.choice==='pass')entry.later=false;
      entry.sent=false;
    }
  });
  if(current&&!live()){
    const c=current.card,r=c.request;
    const reason=!livePC(c.peer)?'电脑连接已断开':r.expires<=t?'审批已超时，已交回电脑':'';
    closeReview();if(reason)toast(reason);
  }
  if(answering&&!validQuestion()){
    const reason=!livePC(answering.card.peer)?'电脑连接已断开':
      answering.card.request.expires<=t?'回答已超时':'';
    closeQuestion();if(reason)toast(reason);
  }
  if(current&&current.card.request.advisory&&(finishQueue.length||queue.some(c=>
      !c.request.advisory&&!notices.get(c.request.id).later))){
    notices.get(current.card.request.id).later=true;
    closeReview();
  }
  const next=queue.find(c=>!notices.get(c.request.id).later);
  if(current&&current.card.request.desktopOnly&&next&&!next.request.desktopOnly)closeReview();
  if(!current&&!answering&&next)openPending(next);
  if(arrived)app.notifyRequest();
  else if(asked&&app.notifyQuestion)app.notifyQuestion();
  if(current)reviewClock();
  if(answering){questionClock();questionReady();}
  nextFinish();
}
$('pending').onclick=()=>{
  if(active!=='home'||submitting)return;
  const list=requests();
  if(list.length===1&&!list[0].request.desktopOnly)resumePending(list[0]);
  else openInbox();
};

function reviewClock(){
  const r=current.card.request;
  const seconds=Math.max(0,r.expires-now());
  $('remaining').hidden=!!r.desktopOnly;
  $('remaining').textContent=r.desktopOnly?'':r.nativeTerminal?'手机 '+elapsed(seconds):elapsed(seconds)+' 后转电脑';
  const count=requests().length-1;
  $('queued').textContent=count>0?'另有 '+count+' 项':'';
}
function fits(box){return box.scrollHeight<=box.clientHeight&&box.scrollWidth<=box.clientWidth;}
function paginate(text){
  const box=$('requestBody'),points=Array.from(text),parts=[];
  if(!box.clientWidth||!box.clientHeight||!points.length)return null;
  for(let from=0;from<points.length;){
    let lo=0,hi=points.length-from;
    while(lo<hi){
      const k=Math.ceil((lo+hi)/2);
      box.textContent=points.slice(from,from+k).join('');
      if(fits(box))lo=k;else hi=k-1;
    }
    if(!lo)return null;
    parts.push(points.slice(from,from+lo).join(''));from+=lo;
  }
  return parts;
}
function unreadable(){
  const n=notices.get(current.card.request.id);if(n)n.later=true;
  closeReview();toast('无法完整展示，请在电脑核对');
}
function openReview(c){
  if(current||submitting||!app)return;
  if(!fresh()||c.request.expires<=now()||!sameRequest(c))return toast('请等候最新的审批状态');
  const r=c.request;
  if(!notices.has(r.id))notices.set(r.id,{sequence:++sequence,expires:r.expires,later:false});
  reviewReturn=active;
  current={card:Object.assign({},c,{request:Object.assign({},r)}),proof:'',rejecting:false,index:0,ready:Infinity};
  show('review');
  $('actions').hidden=!!r.desktopOnly;
  $('waitingPC').hidden=!r.desktopOnly;
  if(r.desktopOnly){
    $('waitingPC').querySelector('h2').textContent=r.nativeTerminal?'请在终端处理':r.nativeQuestion?'请在电脑回答':'已交回电脑';
    $('waitingPC').querySelector('p').textContent=r.nativeTerminal?
      '回到这台电脑的 Codex 终端继续。处理后，手机会自动更新。':r.nativeQuestion?
      '这道题由 Codex 原会话发出。请在该会话作答，手机会自动同步。':
      '请在电脑上的 Codex 原会话中审批。处理后，手机会自动更新。';
  }
  $('phase').hidden=!!r.desktopOnly;
  $('collapsePC').disabled=false;
  sourceLine($('reviewSource'),c);
  $('requestName').textContent=c.name;
  reviewClock();
  current.parts=paginate(r.text);
  if(!current.parts){unreadable();return;}
  stage(true);
}
function stage(initial){
  const c=current,second=!!c.proof||c.rejecting,desktop=!!c.card.request.desktopOnly,r=c.card.request;
  c.ready=performance.now()+(second?760:initial?390:220);
  $('review').classList.toggle('final',second);
  $('phase').textContent=second?'2 / 2':'1 / 2';
  $('reviewTitle').textContent=r.nativeQuestion?'待回复':desktop?'等待电脑处理':
    c.rejecting?'确认中断':second?'二次确认':r.nativeTerminal?'终端审批':'审核请求';
  $('review').classList.toggle('rejecting',c.rejecting);
  $('confirm').querySelector('b').textContent=c.rejecting?'中断':'确认';
  $('confirm').setAttribute('aria-label',c.rejecting?'确认中断本轮任务':'确认');
  $('handOff').textContent=r.nativeTerminal?'只留电脑':'交回电脑';
  $('deny').textContent=r.cancelTurn?'中断本轮':'拒绝';
  $('cancel').querySelector('b').textContent=r.nativeTerminal&&!second?'稍后':'取消';
  $('cancel').setAttribute('aria-label',r.nativeTerminal&&!second?'稍后处理':'取消');
  $('cancelHint').textContent=second?'返回上一步':r.nativeTerminal?'保留此请求':'稍后处理';
  $('handOff').hidden=$('deny').hidden=second||desktop;
  $('cancel').disabled=desktop;
  if(!initial){
    motion($('reviewTitle').parentElement,'change');
    motion($('confirmHint'),'change');
    motion($('cancelHint'),'change');
    $('cancel').focus();
  }
  displayPart(0);
  clearTimeout(armTimer);
  function unlock(){
    if(c!==current||submitting)return;
    if(performance.now()<c.ready){armTimer=setTimeout(unlock,Math.max(12,c.ready-performance.now()+2));return;}
    enableActions();
  }
  if(current)unlock();
}
function enableActions(){
  if(!current)return;
  const ready=!current.card.request.desktopOnly&&live()&&performance.now()>=current.ready;
  const last=current.index===current.parts.length-1;
  $('confirm').disabled=!ready||!last;
  $('handOff').disabled=!ready||!!current.proof||current.rejecting;
  $('deny').disabled=!ready||!!current.proof||current.rejecting||!last;
  $('confirmHint').textContent=submitting?'正在提交…':!last?'请先看完左侧内容':
    current.rejecting?'停止本轮任务':current.proof?'仅允许这一次':'进入二次确认';
}
function displayPart(delta){
  if(!current||submitting)return;
  const n=current.parts.length,idx=clamp(current.index+delta,0,n-1);
  if(delta&&idx===current.index)return;
  current.index=idx;
  $('requestBody').textContent=current.parts[idx];
  if(!fits($('requestBody'))){unreadable();return;}
  $('pages').hidden=n===1;
  $('part').textContent=(idx+1)+' / '+n;
  $('partPrev').disabled=idx===0;$('partNext').disabled=idx===n-1;
  if(delta)motion($('requestBody'),'change');
  enableActions();report();
}
function submit(choice){
  if(!live()||current.card.request.desktopOnly||performance.now()<current.ready)return;
  const id=current.card.request.id;
  // Codex can offer a turn-wide cancellation instead of a plain decline.
  // Never send that decision on the first tap or reuse an allow challenge.
  if(current.rejecting){
    if(choice!=='interrupt'||!current.card.request.cancelTurn||current.proof||
       $('confirm').disabled||current.index!==current.parts.length-1)return;
    choice='deny';
  }else if(choice==='deny'&&current.card.request.cancelTurn){
    if(current.proof||$('deny').disabled||current.index!==current.parts.length-1)return;
    current.rejecting=true;current.recheck=performance.now()+88000;stage(false);return;
  }else if(choice==='allow'){
    if($('confirm').disabled||current.index!==current.parts.length-1)return;
    if(!current.proof){
      const key=app.beginApproval(id);
      if(!key){cancelReview();toast('确认已失效，请重新审核');return;}
      current.proof=key;current.recheck=performance.now()+88000;stage(false);return;
    }
  }else if(current.proof||!['pass','deny'].includes(choice)||(choice==='deny'&&$('deny').disabled))return;
  const proof=current.proof;
  submitting=id;current.proof='';
  notices.get(id).choice=choice;
  notices.get(id).terminal=!!current.card.request.nativeTerminal;
  $('review').querySelectorAll('button').forEach(b=>b.disabled=true);
  enableActions();
  if(choice==='allow')app.confirmOnce(id,proof);
  else app.decide(id,choice);
}
$('partPrev').onclick=()=>displayPart(-1);
$('partNext').onclick=()=>displayPart(1);
$('collapsePC').onclick=$('cancel').onclick=cancelReview;
$('confirm').onclick=()=>submit(current&&current.rejecting?'interrupt':'allow');
$('deny').onclick=()=>submit('deny');
$('handOff').onclick=()=>submit('pass');
function result(x,type){
  if(!submitting||x.route&&x.route!==submitting)return;
  const notice=notices.get(submitting);
  if(notice&&(type==='answer')!==(notice.choice==='answer'))return;
  const origin=(answering||current||{}).card;
  if(notice){notice.sent=!!x.ok;notice.later=true;}
  submitting='';
  if(answering)closeQuestion();else closeReview();
  syncReviews();
  if(!x.ok)toast((origin&&origin.peer?addressName(origin.peer)+' · ':'')+(x.error||'请求已失效'));
  poll();
}
// Vertical movement stays with the browser's scrollable list. A horizontal
// gesture belongs to the row where it started, even when two titles match.
function slideMessage(d){
  if(!swipeDelete.has(d.el))return;
  const distance=clamp(-d.dx,0,d.width);
  const threshold=clamp(d.width*.18,84,132);
  d.remove=distance>=threshold&&distance>1.25*Math.abs(d.dy);
  d.el.classList.add('sliding');
  d.el.classList.toggle('readyToRemove',d.remove);
  d.el.firstChild.style.transform='translate3d('+(-distance)+'px,0,0)';
}
function resetMessage(d){
  d.el.classList.remove('sliding','readyToRemove');
  d.el.firstChild.style.transform='';
}
// The strip is always page-aligned outside a drag. A release can move one page at most.
function startDrag(e){
  // A finger already on the glass when a different request arrives cannot act on it.
  reviewTouch=current&&e.isPrimary?{card:current,proof:current.proof,rejecting:current.rejecting,index:current.index,
    ready:performance.now()>=current.ready}:null;
  if(!e.isPrimary){cancelDrag();return;}
  if(e.button!==0||drag)return;
  const row=e.target.closest('.messageList button');
  if(!row&&e.target.closest('button,input'))return;
  const switchSource=active==='home'&&!$('switchPC').hidden&&e.target.closest('#metrics');
  const area=row?'message':switchSource?'computer':active==='home'?'home':active==='review'&&e.target.closest('#requestPane')?'review':
    active==='pair'?'pair':'';
  if(!area)return;
  const target=row||switchSource||(area==='home'?$('viewport'):area==='review'?$('requestPane'):$('pair'));
  const t=performance.now();
  drag={area,id:e.pointerId,el:target,x:e.clientX,y:e.clientY,width:target.getBoundingClientRect().width,
        time:t,last:t,axis:'',dx:0,dy:0,touch:e.pointerType==='touch'};
}
function moveDrag(e){
  if(!drag||e.pointerId!==drag.id)return;
  const d=drag,dx=e.clientX-d.x,dy=e.clientY-d.y;
  if(!d.axis){
    if(Math.max(Math.abs(dx),Math.abs(dy))<9)return;
    d.axis=Math.abs(dx)>1.25*Math.abs(dy)?'x':'y';
    if(d.area!=='message'||d.axis==='x'){
      try{d.el.setPointerCapture(e.pointerId);}catch(_){}
    }
    if(d.area==='home'&&d.axis==='x')$('cards').style.transition='none';
  }
  if(e.cancelable&&(d.area!=='message'||d.axis==='x'))e.preventDefault();
  if(d.dx!==dx)d.last=performance.now();
  d.dx=dx;d.dy=dy;
  if(d.area==='message'&&d.axis==='x'){slideMessage(d);return;}
  if(d.area!=='home'||d.axis!=='x')return;
  let shift=clamp(dx,-d.width,d.width);
  if((page===0&&dx>0)||(page===total-1&&dx<0))shift*=.1;
  $('cards').style.transform='translate3d('+(-page*d.width+shift)+'px,0,0)';
}
function cancelDrag(){
  if(!drag)return;
  const d=drag;drag=null;
  if(d.axis)blockClicks=performance.now()+300;
  if(d.area==='message')resetMessage(d);
  if(d.area==='home'){position(true);paintHome();}
}
function endDrag(e){
  if(!drag||e.pointerId!==drag.id)return;
  if(e.type==='pointercancel'){cancelDrag();return;}
  moveDrag(e);
  const d=drag,at=performance.now();drag=null;
  if(d.axis)blockClicks=at+290;
  if(d.area==='message'){
    resetMessage(d);
    if(d.remove&&d.el.isConnected&&$(active).contains(d.el))swipeDelete.get(d.el)();
    return;
  }
  if(d.axis==='x'){
    const distance=Math.abs(d.dx),ms=Math.max(1,at-d.time);
    const flick=ms<360&&at-d.last<115&&distance>=Math.max(38,d.width*.065)&&distance/ms>=.55;
    const delta=(distance+.5>=d.width/2||flick)?(d.dx<0?1:-1):0;
    if(d.area==='computer'&&!$('switchPC').hidden&&(flick||distance>=Math.min(92,d.width*.2))){
      const choices=['',...data.liveIDs];
      const index=choices.indexOf(shownPeer)+(d.dx<0?1:-1);
      selectComputer(choices[(index+choices.length)%choices.length],false);
    }
    if(d.area==='home')move(delta);
    if(delta&&d.area==='review')displayPart(delta);
  }else if(app&&d.touch&&['home','computer','pair'].includes(d.area)&&-d.dy>innerHeight*.25&&Math.abs(d.dx)<innerWidth*.14){
    upSwipes=upSwipes.filter(t=>at-t<2400);upSwipes.push(at);
    if(upSwipes.length===3){upSwipes=[];app.exitApp();}
  }
  if(d.area==='home')paintHome();
}
document.addEventListener('pointerdown',startDrag);
document.addEventListener('pointermove',moveDrag,{passive:false});
document.addEventListener('pointerup',endDrag);
document.addEventListener('pointercancel',endDrag);
document.addEventListener('click',e=>{
  if(!e.detail)return;
  const crossed=active==='review'&&(!reviewTouch||reviewTouch.card!==current||
    !current||current.proof!==reviewTouch.proof||current.rejecting!==reviewTouch.rejecting||current.index!==reviewTouch.index||
    !reviewTouch.ready&&e.target.closest('#confirm,#handOff,#deny'));
  if(crossed||performance.now()<blockClicks){e.preventDefault();e.stopImmediatePropagation();}
},true);
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();if(!e.repeat)back();return;}
  if(e.target.closest('textarea,input'))return;
  if((e.key==='Enter'||e.key===' ')&&e.repeat){e.preventDefault();return;}
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
    const delta=e.key==='ArrowLeft'?-1:1;
    if(active==='home')move(delta);
    if(active==='review')displayPart(delta);
  }
});
function promptRetry(){
  if(online||!peers.size||retryState.paused||retryState.rounds<retryState.limit||
     document.hidden||submitting||current||answering||finishCurrent||drag)return;
  if(!['home','settings','computers','pcPicker','linklog'].includes(active))return;
  $('retrySummary').textContent='已尝试 '+retryState.rounds+' 次，是否继续重连？';
  show('retryPage');
}
function updateRetry(state){
  retryState=state;
  if(!online&&peers.size)link(false,state.paused?'已暂停':'未连接');
  if(active==='retryPage'&&(state.paused||state.rounds<state.limit))show('home',true);
  pendingLabel();
  promptRetry();
}
function chooseRetry(resume){
  if(!app||!app.chooseRetry||!app.chooseRetry(resume))return;
  updateRetry(JSON.parse(app.retryStatus()));
  if(resume)poll();
}
$('pauseRetry').onclick=()=>chooseRetry(false);
$('moreRetry').onclick=$('resumeRetry').onclick=()=>chooseRetry(true);
function offline(label){
  link(false,label);
  if(current)closeReview();
  metrics([]);
  pendingLabel();
}
function tick(){
  $('clock').textContent=new Date().toTimeString().slice(0,5);
  promptRetry();
  expireHistory();
  if(peers.size){
    let changed=false;
    frames.forEach((f,id)=>{
      if(f.ok&&f.items)for(const c of f.items){
        if(c.status==='refreshing'&&c.verifiedAt&&!recentFrame(c.verifiedAt)){
          c.status='unknown';changed=true;
        }
      }
      if(f.ok&&!isOnline(f)){
        f.ok=false;changed=true;
        if(!document.hidden&&app&&app.linkStale)app.linkStale(id);
      }
    });
    if(changed){aggregate();return;}
    if(active==='home'&&!document.hidden&&!shownPeer&&data&&data.liveIDs&&data.liveIDs.length>6&&performance.now()-groupChanged>=8000){
      meterGroup=(meterGroup+1)%Math.ceil(data.liveIDs.length/6);
      metrics(data.liveIDs);
    }
  }
  if(data&&online&&!recentFrame(lastFrame))offline('数据过期');
  if(!online||!data||document.hidden)return;
  if(!submitting&&(current&&!live()||answering&&!validQuestion()))syncReviews();
  // The native per-tap proof expires independently. Re-arm the first step
  // without handing back the request or touching its original deadline.
  if(current&&(current.proof||current.rejecting)&&!submitting&&performance.now()>=current.recheck){
    resetProof();stage(false);toast('请重新核对后确认，审批仍在等待');
  }
  if(answering)questionClock();
  if(!current&&!answering&&!finishCurrent&&finishQueue.length)nextFinish();
  if(current)reviewClock();
  if(active==='home'||active==='inbox')pendingLabel();
  if(active==='home'&&trendRotating&&performance.now()-trendChanged>=trendRotation)paintTrends();
  if(active==='home')updateTimers();
}
function receive(type,x){
  if(type==='retry'){updateRetry(x);return;}
  if(type==='pin'){pinState(x);return;}
  if(type==='meter'){capacityUI.receive(x);return;}
  if(type==='battery'){paintBattery(x);return;}
  if(type==='decision'||type==='answer'){result(x,type);return;}
  if(type==='probe'||type==='pair'&&app&&app.peers){enrollment(type,x);return;}
  if(type==='state'&&x.peerId){registerFrame(x);return;}
  if(type==='tones'){setTones(x);return;}
  if(type==='exit'){if(x.error)toast(x.error);else if(!current&&!answering)show('exit');return;}
  busy=false;
  if(x.error){
    if(type==='pair'){pair(x.error);return;}
    offline('已断开');
    if(app&&x.pair)pair(x.error);
    else if(!data)$('empty').querySelector('span').textContent=x.error;
    return;
  }
  if(type==='pair'){
    notices.clear();page=0;data=null;online=false;
    show('home',true);poll();return;
  }
  lastFrame=Date.now();data=x;offset=data.now-Math.floor(Date.now()/1000);
  link(true,'已连接');metrics(['']);paintHome();
  syncReviews();tick();
}
async function poll(){
  if(busy||document.hidden)return;
  if(peers.size&&retryState.rounds>=retryState.limit)return;
  if(active==='pair'&&(!app||!app.peers||!app.ready()))return;
  if(app){
    if(!app.ready()){pair();return;}
    busy=!app.peers;
    if(app.peers&&app.pollSince)app.pollSince(historyCursors());
    else app.poll();
    return;
  }
  busy=true;
  try{
    const res=await fetch('/state',{method:'POST',headers:{Authorization:'Bearer '+secret,'Content-Type':'application/json'},body:'{}'});
    if(!res.ok)throw Error();
    receive('state',await res.json());
  }catch(e){receive('state',{error:'本机预览不可用，请从电脑启动器重新打开。'});}
}
// Some versions of WebView resize only the visual viewport. Use the smaller
// visible rectangle once. Leave the normal page and its scroll position alone.
function fitEditor(){
  const viewport=window.visualViewport,root=document.documentElement;
  const h=viewport?Math.min(innerHeight,Math.floor(viewport.height)):innerHeight;
  const short=innerWidth>h&&(h<=278||innerHeight-h>64);
  root.classList.toggle('editingSpace',short);
  root.classList.toggle('editingTight',short&&h<186);
  root.classList.toggle('editingMini',short&&h<137);
  if(short){
    root.style.setProperty('--edit-space',h+'px');
    root.style.setProperty('--edit-top',Math.max(0,Math.min(innerHeight-h,viewport?viewport.offsetTop:0))+'px');
  }else{
    root.style.removeProperty('--edit-space');root.style.removeProperty('--edit-top');
  }
}
if(window.visualViewport){
  window.visualViewport.addEventListener('resize',fitEditor);
  window.visualViewport.addEventListener('scroll',fitEditor);
}
fitEditor();
window.onresize=()=>{
  fitEditor();
  fitFinishName();
  cancelDrag();position(false);
  paintTrends();
  if(current&&!submitting){
    const wasSecond=!!current.proof||current.rejecting;
    resetProof();current.index=0;current.parts=paginate(current.card.request.text);
    if(!current.parts){unreadable();return;}
    stage(!wasSecond);
  }
};
document.addEventListener('visibilitychange',()=>{
  if(document.hidden)pauseApproval();else{expireHistory();updateFinishClock();syncFinishSweep();poll();}
});
capacityUI.start();pinState();
if(app&&app.battery){
  try{paintBattery(JSON.parse(app.battery()));}catch(_){paintBattery({});}
}
readPeers();
restoreHistory();
if(app&&app.retryStatus&&peers.size)updateRetry(JSON.parse(app.retryStatus()));
report();tick();setInterval(tick,1000);setInterval(poll,2500);poll();
