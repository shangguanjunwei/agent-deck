#!/usr/bin/env python3
"""Agent Deck • local desktop status and authenticated, per-turn responses."""
import ctypes, datetime, hashlib, http.server, ipaddress, json, os, secrets, socket, socketserver
import sqlite3, ssl, subprocess, sys, threading, time, contextlib, re
from pathlib import Path
HERE=Path(__file__).resolve().parent
COMPANION_VERSION='0.13.2'

sys.path.insert(0,str(HERE))
import questions, native_questions, machine, handoff, connection_log, terminal_link
from approval_window import PHONE_SECONDS
from local_link import storage
KEYS=storage()
HOME=Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).resolve()
DB=HOME/'state_5.sqlite'
HISTORY=HOME/'thread_history_1.sqlite'
SOCK=KEYS/'ask.sock'
PORTABLE=(HERE/'portable').exists()
ANCHOR=(KEYS/'anchor').read_text(encoding='utf-8').strip() if (KEYS/'anchor').is_file() else ''
visible=(KEYS/'visible').read_text(encoding='utf-8').splitlines() if (KEYS/'visible').is_file() else []
lock=threading.RLock()
cache={}; pending={}; on_desktop={}; lastphone=0; metrics={}; preview=''; phone=''; paircode=''; tries=0; until=0
trust='unknown'; relay=False; ticket=''; device=machine.host_name()
POLL_TTL=9
seen={'version':None,'seen':0,'closed':[]}
mobile_replies={}
pair_hash=''
terminals=terminal_link.Hub(sys.modules[__name__])

def phone_online():
    # Both clocks expire the lease. A suspended computer or a clock correction
    # must not make a stale connection appear current.
    with lock:
        return bool(phone and lastphone and 0<=time.time()-lastphone<POLL_TTL
                    and 0<=time.monotonic()-seen.get('mono',-POLL_TTL)<POLL_TTL)

def away(view):
    global lastphone
    with lock:
        if view not in seen['closed']:seen['closed']=(seen['closed']+[view])[-32:]
        if view==seen.get('view'):lastphone=0

def record_poll(identity,view,began,version,ok,result=None):
    global lastphone
    with lock:
        if identity!=phone or view in seen['closed'] or began<seen.get('began',-1):return
        old=seen.get('view')
        if old and old!=view:away(old)
        seen.update(began=began,view=view)
        if not ok or time.monotonic()-began>=POLL_TTL:
            lastphone=0
            return
        lastphone=time.time()
        if seen['version']!=version:
            with contextlib.suppress(OSError):machine.write_private(KEYS/'client',str(version))
        seen.update(version=version,seen=lastphone,mono=time.monotonic())
        if pending and result:
            for card in result['items']:
                for v in [card.get('request')]+card.get('additional',[]):
                    if v and not v.get('desktopOnly') and v['id'] in pending:
                        pending[v['id']]['offered']=True

def connect(db):
    return sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=.35)

def choose_account():
    global ANCHOR
    if ANCHOR:return
    with contextlib.closing(connect(DB)) as con:
        choices=con.execute("""select id,creator_user_id,creator_account_id,updated_at
        from threads where archived=0 and attached_thread_parent_id is null and source in ('vscode','cli','appServer')
        order by updated_at desc""").fetchall()
    groups={}
    for row in choices:groups.setdefault(row[1:3],row)
    accounts=list(groups.values())
    if not accounts:raise SystemExit('请先使用这台电脑的 Codex 创建本地会话。')
    pick=0
    if len(accounts)>1:
        print('这台电脑上有多个账户，按最近活动时间选择一个。')
        for index,row in enumerate(accounts,1):
            print(index,datetime.datetime.fromtimestamp(row[3]).strftime('%Y-%m-%d %H:%M'),row[0][:14])
        n=os.environ.get('CODEX_DECK_ACCOUNT','')
        if not n:
            if not sys.stdin.isatty():raise SystemExit('请在本机终端选择账户。')
            n=input('输入编号  ').strip()
        if not n.isdecimal() or not 1<=int(n)<=len(accounts):raise SystemExit('未选择账户。')
        pick=int(n)-1
    ANCHOR=accounts[pick][0]
    machine.write_private(KEYS/'anchor',ANCHOR+'\n')

def read_fault(exc):
    """Classify locally. Never log the SQLite message, SQL, filenames or user data."""
    if isinstance(exc,(PermissionError,FileNotFoundError)):return 'access'
    if isinstance(exc,OSError):return 'io'
    code=getattr(exc,'sqlite_errorcode',0) or 0
    text=str(exc).lower()
    if (code&255) in (5,6) or 'locked' in text or 'database is busy' in text:return 'busy'
    if (code&255) in (3,8,14,23) or 'unable to open database' in text:return 'access'
    if (code&255)==17 or 'no such' in text or 'schema' in text:return 'schema'
    if (code&255) in (11,26) or 'malformed' in text or 'not a database' in text:return 'invalid'
    if (code&255)==10 or 'disk i/o' in text:return 'io'
    return 'other'

def rows():
    # A short lock should not fail the whole poll. Keep the account filter on
    # every attempt and never substitute a stale list from a different account.
    try:return read_rows()
    except sqlite3.OperationalError as exc:
        if read_fault(exc)!='busy':raise
    time.sleep(.075)
    return read_rows()

def read_rows():
    other=','.join('?' for _ in visible) or 'NULL'
    with contextlib.closing(connect(DB)) as con:
        return con.execute(f"""select t.id,t.name,substr(t.title,1,54),t.rollout_path,t.updated_at,t.cwd,t.approval_mode
          from threads t join threads a on a.id=? where ((a.creator_user_id is t.creator_user_id
          and a.creator_account_id is t.creator_account_id) or t.id in ({other})) and t.archived=0
          and t.source in ('vscode','cli','appServer') and t.attached_thread_parent_id is null
          order by t.updated_at desc""",[ANCHOR]+visible).fetchall()

def turnstate(con,tid,native=False):
    rec=con.execute("""select turn_id,status,started_at,completed_at from thread_turns where thread_id=?
                       order by rollout_ordinal desc limit 1""",(tid,)).fetchone()
    if not rec:return {}
    turn,status,start,end=rec
    st={'inProgress':'run','completed':'done','interrupted':'stop','failed':'failed'}.get(status,'unknown')
    opened=[];hints=[];step=''
    if st=='run':
        last=con.execute("""select item_type from thread_items where thread_id=? and turn_id=? and item_type in
                 ('agentMessage','userMessage','commandExecution','fileChange','mcpToolCall','webSearch','sleep','requestUserInput','toolRequestUserInput')
                 order by rollout_ordinal desc limit 1""",(tid,turn)).fetchone()
        if last:
            step={'agentMessage':'回复','commandExecution':'命令','fileChange':'文件修改','mcpToolCall':'工具调用',
                  'webSearch':'搜索','sleep':'等待','userMessage':'用户消息'}.get(last[0],'事件')
        opened,hints=questions.open_items(con,tid,turn,native,separate=True)
    return dict(status=st,turn=turn,start=int(start or 0),end=int(end or 0),question=bool(opened),
                notices=opened if native else [],hints=hints,step=step)

def history():
    return connect(HISTORY)
def running(row):
    try:
        with contextlib.closing(history()) as con:
            state=turnstate(con,row[0])
    except (sqlite3.Error,OSError):
        try:state=inspect(row[3])
        except (OSError,TypeError):return ''
    return state.get('turn','') if state.get('status')=='run' else ''
def current(row,turn):
    return bool(turn) and running(row)==turn

def hookcheck():
    global trust
    last=None;when=0
    while True:
        try:
            key=tuple(p.stat().st_mtime_ns if p.is_file() else 0 for p in (HOME/'hooks.json', HOME/'config.toml'))
            if last!=key or time.time()>when:
                last=key;when=time.time()+300
                result=subprocess.run([sys.executable,'-IB',str(HERE/'check_hooks.py')],timeout=12,capture_output=True,text=True)
                trust=result.stdout.strip() if result.returncode==0 else 'unknown'
        except Exception:trust='unknown'
        time.sleep(6)
def inspect(p):
    path=Path(p).resolve()
    if (HOME/'sessions') not in path.parents: return {}
    stat=path.stat()
    mark=(stat.st_mtime_ns,stat.st_size)
    previous=cache.get(p)
    if previous and previous[0]==mark:return previous[1]
    # Seek backwards only to the last lifecycle marker. Never export transcript contents.
    out={}; end=stat.st_size; tail=b''
    with path.open('rb') as f:
        while end>0 and stat.st_size-end<16*1024*1024:
            start=max(0,end-65536); f.seek(start); lines=(f.read(end-start)+tail).split(b'\n'); end=start
            tail=lines.pop(0) if start else b''
            for line in reversed(lines):
                if b'"event_msg"' not in line or not any(x in line for x in [b'"task_started"',b'"task_complete"',b'"turn_aborted"']):continue
                try:
                    ev=json.loads(line)
                    if ev['type']!='event_msg':continue
                    item=ev['payload'];st={'task_started':'run','task_complete':'done','turn_aborted':'stop'}.get(item['type'])
                    if not st: continue
                    out={'status':st,'start':int(item.get('started_at') or 0),'end':int(item.get('completed_at') or 0),
                        'turn':item.get('turn_id',''),'change':int(stat.st_mtime)}
                    break
                except (ValueError,TypeError,KeyError): pass
            if out:break
    cache[p]=mark,out
    return out

def key(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()[:24]
HISTORY_PAGE=128
def history_cursor(value,now):
    if (isinstance(value,list) and len(value)==2 and type(value[0]) is int and 0<value[0]<=now
            and isinstance(value[1],str) and (not value[1] or re.fullmatch('[0-9a-f]{24}',value[1]))):
        return tuple(value)
    # First pairing seeds a baseline. A cursor from the future means the
    # desktop clock moved backwards, so recheck just the recent overlap.
    return max(1,now-60),''

def newer_start(row,info,now):
    """Cover the short interval between a new local turn and its history index update."""
    end=info.get('end')
    if info.get('status') not in ('done','failed','stop') or not end:
        return None
    if not row[4] or row[4]<=end or now-row[4]>300:
        return None
    try:
        event=inspect(row[3])
    except (OSError,TypeError,ValueError):
        return None
    if (event.get('status')=='run' and event.get('turn') and event['turn']!=info.get('turn')
            and end<event.get('start',0)<=now and now-event['start']<=300):
        return event

def snapshot(native=False,client_version=None,history_after=None,active_only=False,diagnostic=None):
    reported=set()
    def note(source,exc):
        event=source+'_'+read_fault(exc)
        if diagnostic and event not in reported:
            reported.add(event)
            diagnostic(event)
    now=int(time.time());cards=[];records=rows();finished={}
    paged=client_version is not None and client_version>=18
    active_only=active_only and paged and client_version>=24
    after=history_cursor(history_after,now) if paged else (now-900,'')
    visible_threads={r[0] for r in records}
    with lock:
        for rid,r in list(on_desktop.items()):
            if r['thread'] not in visible_threads:on_desktop.pop(rid,None)
        reqs=list(pending.values())+list(on_desktop.values())
        # Retain only opaque receipts for this turn, never answer text.
        receipts=dict(mobile_replies)
    with contextlib.ExitStack() as stack:
        try:
            con=stack.enter_context(contextlib.closing(history()))
            con.execute('begin')
        except sqlite3.Error as exc:
            note('history',exc)
            con=None
        history_ready=con is not None
        completions_ready=True
        if con and paged:con.create_function('deck_turn',2,lambda i,t:key(i+'/'+str(t)))
        for row in records:
            i,name,title,path,updated,cwd,policy=row
            try:info=turnstate(con,i,native or bool(receipts)) if con else {}
            except sqlite3.Error as exc:
                note('history',exc)
                info={};history_ready=False
                # A locked database applies to the transaction. Don't spend the
                # full SQLite timeout again for every session in the account.
                if read_fault(exc)=='busy':con=None
            source='turn' if info else 'event'
            indexed=bool(info)
            if not info:
                try:info=inspect(path)
                except (OSError,TypeError):info={}
            elif (started:=newer_start(row,info,now)):
                # Report the start while the index catches up. Approval checks
                # still use the authoritative turn, never a predicted request.
                info=started
                source='event'
            st=info.get('status','unknown')
            change=info.get('end') or updated
            if st=='run':
                try:change=max(updated,int(Path(path).stat().st_mtime))
                except (OSError,TypeError):pass
                # If a live terminal already cleared its input flag, an older
                # database row cannot re-open the form. Live requests below win.
                if info.get('question') and terminals.input_waiting(i) is False:
                    info['notices']=[];info['question']=False
                if info.get('question'):st='reply'
                # A live turn can wait on a long tool call without appending events.
                # Only infer staleness when we have no authoritative turn record.
                elif source=='event' and now-change>300:st='quiet'
            active=[];hints=[]
            for r in reqs:
                if r['thread']!=i:continue
                if source=='event' and indexed:continue
                view=r['view']
                if info.get('status')=='unknown' or not info.get('turn'):continue
                # Native callbacks may belong to an already running parent
                # item. Only their exact server request resolves that callback.
                if (info.get('status')!='run' or info['turn']!=r['turn'] or
                        (not view.get('nativeTerminal') and handoff.resolved(con,r))):
                    with lock:
                        if view.get('desktopOnly'):on_desktop.pop(view['id'],None)
                        else:r['retired'].set()
                    continue
                if (client_version is not None and client_version<16 and view.get('nativeTerminal')
                        and view.get('cancelTurn')):
                    # Old clients label a turn-ending cancel as a simple deny.
                    # They must not receive the actionable request ID.
                    active.append(dict(id=questions.notice_id('old-client',r['turn'],view['id'],0),kind='终端审批',
                        desktopOnly=True,expires=0,text='请在电脑的 Codex 终端处理，或先将手机升级至 0.15。'))
                elif view.get('desktopOnly'):
                    if not view.get('nativeTerminal') and not r.get('call'):
                        # We returned control to the desktop without an item ID.
                        # This can never prove the computer is still waiting.
                        if native:hints.append(dict(view,advisory=True,unverified=True))
                    else:active.append(view)
                elif not r['event'].is_set() and not expired(r):active.append(view)
                elif r.get('answer')=='pass' or (not r['event'].is_set() and not view.get('questions')):
                    active.append(desktop_view(view))
            # A desktop-only item can never block a decision on another request.
            active.sort(key=lambda req:(bool(req.get('desktopOnly')),req['expires']))
            if native or receipts:
                followed={r['view']['id'] for r in reqs if r.get('origin') and r['thread']==i and r['turn']==info.get('turn')}
                for r in reqs:
                    if r.get('native_input') and r['thread']==i and r['turn']==info.get('turn'):
                        # The live server owns the entire form, including any
                        # questions that must remain private to the terminal.
                        followed.update(questions.notice_id(i,r['turn'],r['call'],k) for k in range(12))
                notices=[v for v in info.get('notices',[]) if v['id'] not in receipts and v['id'] not in followed]
                if native:
                    active.extend(notices)
                    hints.extend(v for v in info.get('hints',[]) if v['id'] not in receipts and v['id'] not in followed)
                if st=='reply' and not notices and not active:st='run'
                if receipts and info.get('turn'):
                    with lock:
                        for rid,(thread,turn) in receipts.items():
                            if thread==i and (turn!=info['turn'] or info['status']!='run'):mobile_replies.pop(rid,None)
            req=active[0] if active else None
            if req:st='reply' if req.get('questions') or req.get('nativeQuestion') else 'ask'
            clean=machine.clean_name(name or title or '未命名会话')[:54] or '未命名会话'
            turn=info.get('turn') or ''
            card=dict(id=key(i),name=clean,status=st,turn=key(i+'/'+turn) if turn else '',
                start=info.get('start',0),end=info.get('end',0),change=change,request=req,additional=active[1:],
                step=info.get('step',''),source=source,policy=policy)
            if hints and st in ('run','reply','ask'):
                if client_version is not None and client_version>=18:card['hints']=hints
                elif not req and st=='run':card['step']='电脑有提问' if hints[0].get('nativeQuestion') else '已交回电脑'
            if not active_only or st not in ('done','stop','failed'):
                cards.append(card)
            # Preserve short turns that both start and finish within a single polling interval.
            if paged and con and indexed:
                # A failed history page must not discard live cards or advance the phone cursor.
                if not completions_ready:continue
                try:
                    for ident,started,ended in con.execute("""select deck_turn(thread_id,turn_id) as done_id,
                        started_at, completed_at from thread_turns where thread_id=? and turn_id!=''
                        and status='completed' and completed_at>=? and (completed_at>? or done_id>?)
                        order by completed_at,done_id limit ?""",(i,after[0],*after,HISTORY_PAGE+1)):
                        finished[ident]=dict(id=card['id'],turn=ident,name=clean,start=int(started or 0),end=int(ended))
                except sqlite3.Error as exc:
                    note('completed',exc)
                    history_ready=completions_ready=False
            elif con and indexed:
                for tid,started,ended in con.execute("""select turn_id,started_at,completed_at
                  from (select turn_id,status,started_at,completed_at from thread_turns where thread_id=?
                  order by rollout_ordinal desc limit 24) where status='completed' and completed_at>=?""",(i,now-900)):
                    if tid and ended:
                        ident=key(i+'/'+tid)
                        finished[ident]=dict(id=card['id'],turn=ident,name=clean,start=int(started or 0),end=int(ended))
            elif st=='done' and card['turn'] and (card['end'],card['turn'])>after:
                finished[card['turn']]={k:card[k] for k in ('id','turn','name','start','end')}
    cards.sort(key=lambda c:({'ask':0,'reply':1,'run':2,'quiet':3}.get(c['status'],4),-c['change']))
    for p in set(cache)-{r[3] for r in records}:cache.pop(p,None)
    result=dict(now=now,items=cards,metrics=metrics,relay=relay,trust=trust,version=13,companionVersion=COMPANION_VERSION,
                computer=device,platform=machine.OS)
    ordered=sorted(finished.values(),key=lambda e:(e['end'],e['turn']))
    if paged:
        if active_only:
            result['totalSessions']=len(records)
        result['historyReady']=history_ready
        result['completed']=ordered[:HISTORY_PAGE] if history_ready else []
        if history_ready and len(ordered)>HISTORY_PAGE:
            last=result['completed'][-1]
            result['completedNext']=[last['end'],last['turn']]
    else:result['completed']=ordered[-120:]
    return result

def other_system():
    global metrics
    previous=None
    while True:
        try:
            ticks,idle,total,free=machine.other_usage()
            used=min(total,max(0,total-free))
            d=dict(ram=round(100*used/total),used=round(used/2**30,1),total=round(total/2**30,1))
            if previous and ticks>previous[0]:
                d['cpu']=max(0,min(100,round(100*(1-(idle-previous[1])/(ticks-previous[0])))))
            previous=ticks,idle;metrics=d
        except (OSError,ValueError,KeyError,ZeroDivisionError):pass
        time.sleep(4 if 'cpu' in metrics else 1)

def system():
    global metrics
    if sys.platform!='darwin':return other_system()
    lib=ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    host=lib.mach_host_self(); prev=None
    def stats(flavor,n):
        v=(ctypes.c_uint*n)();size=ctypes.c_uint(n)
        if lib.host_statistics(host,flavor,ctypes.byref(v),ctypes.byref(size))!=0:raise ValueError()
        return list(v)
    total=int(subprocess.check_output(['/usr/sbin/sysctl','-n','hw.memsize']))
    pagesize=os.sysconf('SC_PAGE_SIZE')
    while True:
        try:
            cur=stats(3,4); data={}
            mem=(ctypes.c_uint*64)();count=ctypes.c_uint(64)
            if lib.host_statistics64(host,4,ctypes.byref(mem),ctypes.byref(count))!=0 or count.value<36:raise ValueError()
            if prev:
                diff=[(a-b)%2**32 for a,b in zip(cur,prev)]
                data['cpu']=round(100*(1-diff[2]/max(1,sum(diff))))
            # vm_statistics64: internal + wired + compressed physical - purgeable.
            used=max(0,min(total,(int(mem[35])+mem[3]+mem[32]-mem[22])*pagesize))
            data.update(ram=round(100*used/total),used=round(used/2**30,1),total=round(total/2**30,1))
            metrics=data;prev=cur
        except Exception:pass
        time.sleep(1 if not prev or 'cpu' not in metrics else 4)

def expired(r):
    return time.monotonic()>=r['until'] or time.time()>=r['deadline']

def desktop_view(view):
    return dict(view,desktopOnly=True,expires=0)

def valid_turn(row,r):
    if not current(row,r['turn']):return False
    if r.get('channel') or not r.get('call'):return True
    try:
        with contextlib.closing(history()) as con:return not handoff.resolved(con,r)
    except (sqlite3.Error,OSError):return False

def native_answered(r):
    if not r.get('origin'):return False
    with contextlib.closing(history()) as con:
        return native_questions.answered(con,r['thread'],r['turn'],r['origin'])

def decide(ident,choice,form=False,source='paired-phone'):
    with lock:
        if not isinstance(ident,str):return False
        r=pending.get(ident)
        if not r or bool(r['view'].get('questions'))!=form or expired(r) or r['retired'].is_set() or r['event'].is_set():return False
        if form:
            if native_answered(r):return False
            r['answer']=questions.answers(r['view']['questions'],choice)
        elif choice in ('allow','deny','pass'):r['answer']=choice
        else:return False
        r['source']=source
        r['event'].set()
    if r.get('channel'):return r['channel'].respond(r)
    return r['ack'].wait(3) and r['delivered']

def desktop_request(h):
    # Only the local ticket-authenticated relay can request a handoff. The
    # computer gets the original Codex prompt; there is no local approve API.
    if h.get('action')=='take':
        if decide(h.get('id'),'pass',source='local-handoff'):return {'ok':True}
        return {'error':'这项请求已经转交、处理或结束，请核对原会话。'}
    with lock:
        live=[r for r in pending.values() if not r.get('channel') and not r['view'].get('questions') and
              not r['event'].is_set() and not r['retired'].is_set() and not expired(r)]
        if h.get('action')=='list':
            return {'requests':[dict(id=r['view']['id'],name=r['name'],kind=r['view']['kind'],
                                     seconds=max(0,int(r['deadline']-time.time()))) for r in live]}
        if h.get('action')=='detail':
            for r in live:
                if r['view']['id']==h.get('id'):return dict(name=r['name'],text=r['view']['text'])
    return {'error':'请求已变化，请刷新。'}

class Hook(socketserver.StreamRequestHandler):
    """Local clients only. Legacy Unix socket for the existing trusted macOS hook."""
    legacy=True
    def message(self,value):
        self.wfile.write(json.dumps(value,ensure_ascii=False).encode('utf-8')+b'\n')
    def fail(self,message):
        if not self.legacy:self.message({'error':message})
    def offline(self,kind):
        if kind!='permission':return self.fail('请先打开已配对手机上的 Agent Deck')
        # An empty legacy reply leaves the decision to Codex.
        if not self.legacy:self.message({'choice':'pass','source':'offline'})
    def follow(self,row,turn,title,limit):
        import select
        tid=row[0]
        with contextlib.closing(history()) as con:
            after=native_questions.position(con,tid,turn)
        until=time.monotonic()+min(90,limit)
        # The helper is a listener for one future ordinary question. It never
        # creates a second desktop prompt and cannot select or approve anything.
        self.message({'listening':True})
        while time.monotonic()<until:
            if select.select([self.connection],[],[],.18)[0]:return None
            with contextlib.closing(history()) as con:
                group=native_questions.lookup(con,tid,turn,after,title)
            if group:
                if not current(row,turn):raise ValueError('原会话已结束')
                return group
        raise ValueError('未等到匹配的 Codex 原生问题')

    def desktop_done(self):
        self.message({'source':'codex-desktop','handled':True})
        self.connection.settimeout(1.4)
        self.rfile.read(8)

    def handle(self):
        self.connection.settimeout(3)
        try:
            h=json.loads(self.rfile.readline(62000))
            if not isinstance(h,dict):return
            if self.legacy:kind='permission'
            else:
                if not ticket or not secrets.compare_digest(ticket,h.get('ticket','')):return
                kind=h.get('kind')
                if kind=='desktop' and relay:return self.message(desktop_request(h))
                if kind=='terminal' and relay:return self.message(terminals.access(h))
                if kind not in ('check','permission','question'):return
            if not relay:return
            # The official terminal's own Codex server must issue its original
            # approval. The hook abstains only for this registered local server.
            if kind=='permission' and isinstance(h.get('session_id'),str) and terminals.owns(h['session_id']):
                if not self.legacy:self.message({'choice':'pass','source':'native-terminal'})
                return
            if not phone_online():return self.offline(kind)
            if kind!='permission' and (seen.get('version') or 0)<7:return self.fail('请先更新手机应用')
            match=next((r for r in rows() if r[0]==h.get('session_id')),None)
            if not match:return self.fail('未找到本机当前账户的会话')
            turn=running(match)
            if not turn:return self.fail('这轮会话已经结束或无法核实')
            if kind=='check':return self.message({'ready':True})
            origin=None
            if kind=='permission':
                if h.get('hook_event_name')!='PermissionRequest' or h.get('tool_name') not in ('Bash','apply_patch'):return
                inp=h['tool_input'];command=inp['command'];reason=inp.get('description') or ''
                if set(inp)-{'command','description'} or not command or not isinstance(command,str):return
                if h.get('turn_id')!=turn or not h.get('cwd'):return
                typ='命令' if h['tool_name']=='Bash' else '文件补丁'
                if questions.HIDDEN.search(command+reason+h['cwd']):return
                if '\n' in reason+h['cwd'] or '\t' in reason+h['cwd']:return
                content='目录  '+h['cwd']+'\n说明  '+(reason or '无附加说明')+'\n'+typ+'  '+command
                if len(content)>2400:return
                view=dict(text=content,kind=typ);ttl=PHONE_SECONDS
            else:
                ttl=h.get('timeout')
                if type(ttl)!=int or not 30<=ttl<=900:return self.fail('等待时间无效')
                try:
                    if h.get('follow') is True:
                        if (seen.get('version') or 0)<15:return self.fail('请先更新手机应用')
                        begin=time.monotonic()
                        origin=self.follow(match,turn,h.get('title'),ttl)
                        if not origin:return
                        ttl-=time.monotonic()-begin
                        if ttl<=0:return self.fail('回答已超时')
                        qs=origin['schema']
                    else:qs=questions.normalize(h.get('questions'))
                except ValueError as e:return self.fail(str(e))
                view=dict(questions=qs,kind='选择或回答' if qs[0]['options'] else '文字回复')
            rid=origin['id'] if origin else secrets.token_hex(16);ev=threading.Event()
            call=handoff.identify(HOME,match[3],turn,h) if kind=='permission' else ''
            started=time.time()
            view.update(id=rid,expires=int(started+ttl))
            r={'thread':match[0],'turn':turn,'event':ev,'answer':None,'ack':threading.Event(),
               'delivered':False,'view':view,'call':call,'retired':threading.Event(),
               'name':machine.clean_name(match[1] or match[2] or '未命名会话')[:54],
               'deadline':started+ttl,'until':time.monotonic()+ttl}
            if origin:
                r['origin']=origin
                if native_answered(r):return self.desktop_done()
            with lock:
                if kind=='permission' and not phone_online():return self.offline(kind)
                if rid in pending or rid in mobile_replies:return self.fail('这道题已连接或已回答')
                if len(pending)>=100:return self.fail('待处理请求过多，请稍后重试')
                pending[rid]=r
            transfer=False
            try:
                import select
                while not ev.wait(max(0,min(.4,r['until']-time.monotonic()))):
                    if r['retired'].is_set():return self.fail('原请求已结束')
                    if select.select([self.connection],[],[],0)[0]:return
                    if origin and native_answered(r):return self.desktop_done()
                    if kind=='permission':
                        # A cable or Wi-Fi drop can race the last heartbeat. If
                        # no successful state ever carried this request, stop
                        # holding up the native prompt when that lease lapses.
                        with lock:
                            if not r.get('offered') and not ev.is_set() and not phone_online():
                                r['retired'].set()
                                return self.offline(kind)
                    if expired(r):
                        if kind=='question':return self.fail('回答已超时')
                        with lock:
                            if not ev.is_set():r['answer']='pass';ev.set()
                        break
                    if kind=='question' and time.time()-seen['seen']>60:return self.fail('问答连接中断')
                if (r['retired'].is_set() or select.select([self.connection],[],[],0)[0]
                    or not valid_turn(match,r)):return self.fail('原请求已结束')
                # Expiry and manual handoff never emit allow/deny. Late decisions
                # cannot be applied to a new request or to the native prompt.
                if expired(r) and r['answer']!='pass':
                    if kind=='question':return self.fail('回答已超时')
                    transfer=True
                    return self.fail('手机审批已交回电脑')
                if origin and native_answered(r):return self.desktop_done()
                if kind=='question':self.message({'source':r['source'],'answers':r['answer']})
                elif self.legacy:self.wfile.write(r['answer'].encode())
                else:self.message({'choice':r['answer'],'source':r.get('source','timeout')})
                self.connection.settimeout(1.4)
                transfer=r['answer']=='pass'
                r['delivered']=(transfer or self.rfile.read(8)==b'accepted')
            finally:
                with lock:
                    pending.pop(rid,None)
                    if origin and r['delivered'] and r.get('source')=='paired-phone':
                        if len(mobile_replies)>=512:mobile_replies.pop(next(iter(mobile_replies)),None)
                        mobile_replies[rid]=(match[0],turn)
                    if transfer and not r['retired'].is_set():
                        on_desktop[rid]=dict(thread=match[0],turn=turn,call=call,view=desktop_view(view))
                r['ack'].set()
        except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):return

class LocalClient(Hook):
    legacy=False

def local_start():
    global ticket
    ticket=secrets.token_urlsafe(32)
    listener=socketserver.ThreadingTCPServer(('127.0.0.1',0),LocalClient)
    listener.daemon_threads=True
    machine.write_private(KEYS/'relay.json',json.dumps(dict(port=listener.server_address[1],ticket=ticket)))
    threading.Thread(target=listener.serve_forever,daemon=True).start()
    return listener

class Server(http.server.ThreadingHTTPServer):
    daemon_threads=True
    journal=None
    def server_close(self):
        if self.journal:self.journal.stop()
        super().server_close()
    def handle_error(self,request,client_address):
        # Fingerprint enrollment intentionally ends before HTTP, as do ordinary LAN disconnects.
        if isinstance(sys.exc_info()[1],(ssl.SSLError,ConnectionResetError,BrokenPipeError,TimeoutError,socket.timeout)):return
        if self.journal:self.journal.brief('handler_error')
        super().handle_error(request,client_address)
    def verify_request(self,request,client_address):
        ip=client_address[0]
        return ipaddress.ip_address(ip).is_loopback or bool(self.tls and machine.private(ip))
    def get_request(self):
        s,a=super().get_request();s.settimeout(5)
        if self.tls: s=self.tls.wrap_socket(s,server_side=True,do_handshake_on_connect=False)
        return s,a
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def handle(self):
        self.began=time.monotonic()
        self.poll_id=None
        self.journal=self.server.journal
        if not self.journal:return super().handle()
        try:self.connection.do_handshake()
        except OSError:
            self.journal.brief('tls_incomplete')
            return
        try:super().handle()
        finally:
            if not getattr(self,'command',None):self.journal.brief('http_incomplete')
    def send(self,data,status=200,mime='application/json'):
        b=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
        try:
            self.send_response(status);self.send_header('Content-Type',mime+'; charset=utf-8');self.send_header('Content-Length',str(len(b)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Frame-Options','DENY');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers();self.wfile.write(b)
        except OSError:
            if self.poll_id is not None:self.journal.sent(self.poll_id,status,self.began,False)
            self.close_connection=True
            return False
        if self.poll_id is not None:self.journal.sent(self.poll_id,status,self.began,True)
        return True
    def do_GET(self):
        files={'/':('index.html','text/html'),'/deck.css':('deck.css','text/css'),'/deck.js':('deck.js','text/javascript')}
        if self.server.tls or self.path not in files:return self.send({},404)
        f,m=files[self.path];self.send((HERE/'ui'/f).read_bytes(),mime=m)

    def do_POST(self):
        global tries,phone,lastphone,paircode,pair_hash
        try:
            size=int(self.headers.get('Content-Length',0))
            if not 0<size<=(49000 if self.path=='/answer' else 1024) or self.headers.get('Content-Type','').split(';')[0]!='application/json':
                return self.send({},400)
            payload=json.loads(self.rfile.read(size)); auth=self.headers.get('Authorization','')
            if not isinstance(payload,dict):raise ValueError()
            with lock:
                if self.server.tls and self.path=='/pair':
                    if not (paircode or pair_hash) or time.time()>=until or tries>=6:
                        return self.send({'error':'配对码已失效，请在电脑端重新获取'},403)
                    tries+=1
                    code=str(payload.get('code',''))
                    value=hashlib.sha256(code.encode('utf-8')).hexdigest() if pair_hash else code
                    if not re.fullmatch('[0-9]{8}',code) or not secrets.compare_digest(pair_hash or paircode,value):
                        return self.send({'error':'配对码不正确'},403)
                    raw=secrets.token_urlsafe(32)
                    new_hash=hashlib.sha256(raw.encode('ascii')).hexdigest()
                    machine.write_private(KEYS/'paired',new_hash+'\n')
                    phone=new_hash;paircode='';pair_hash='';lastphone=0
                    seen.clear();seen.update(version=None,seen=0,closed=[])
                    print('已配对一台手机。关闭本窗口即可停止服务。',flush=True)
                    return self.send(dict(token=raw,computer=device,platform=machine.OS))
                if self.server.tls:
                    valid=phone and auth.startswith('Bearer ') and secrets.compare_digest(
                        phone,hashlib.sha256(auth[7:].encode('utf-8')).hexdigest())
                else:valid=bool(preview) and secrets.compare_digest('Bearer '+preview,auth)
                if not valid:
                    if self.journal:self.journal.brief('auth_failed')
                    return self.send({'error':'请重新配对'},401)
                if self.server.tls and self.path in ('/state','/away'):
                    identity=phone
                    view=payload.get('viewId','')
                    if not isinstance(view,str) or (view and not re.fullmatch('[0-9a-f]{32}',view)):raise ValueError()
                    if self.path=='/away':
                        if not view:raise ValueError()
                        away(view)
                        return self.send({'ok':True})
                    version=payload.get('version',1)
                    if type(version)!=int or not 1<=version<=1000:version=1
            if self.path=='/state':
                # Only paired phone polls participate. Never log the request body or the snapshot.
                ack=ok=False;result=None
                try:
                    if self.journal:self.poll_id,ack=self.journal.received(payload,version)
                    result=snapshot(native=bool(self.server.tls and relay and version>=15),
                                    client_version=version if self.server.tls else None,
                                    history_after=payload.get('historyAfter') if self.server.tls else None,
                                    active_only=payload.get('activeOnly') is True and bool(self.server.tls),
                                    diagnostic=self.journal.brief if self.journal else None)
                    if ack:result['linkAck']=self.poll_id
                    ok=self.send(result)
                    return
                finally:
                    if self.server.tls:record_poll(identity,view,self.began,version,ok,result)
            if self.path=='/decision' and self.server.tls and relay:
                if decide(payload.get('id'),payload.get('choice')):return self.send({'ok':True})
                return self.send({'error':'请求已失效，请查看电脑'},409)
            if self.path=='/answer' and self.server.tls and relay:
                if decide(payload.get('id'),payload.get('answers'),True):return self.send({'ok':True})
                return self.send({'error':'未能核实送达，请查看原会话'},409)
            self.send({},404)
        except (ValueError,TypeError):self.send({'error':'请检查提交内容'},400)
        except (sqlite3.Error,OSError) as exc:
            if self.path=='/state' and self.journal:self.journal.brief('index_'+read_fault(exc))
            self.send({'error':'无法读取本机 Codex 记录'},503)

def start(host,port,secure):
    s=Server((host,port),Handler);s.tls=None
    if secure:
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(KEYS/'cert.pem',KEYS/'key.pem');s.tls=ctx
        s.journal=connection_log.Journal(KEYS,host)
        s.journal.launch()
    threading.Thread(target=s.serve_forever,daemon=True).start()
    return s

def main():
    global preview,relay,paircode,until,phone,device
    os.umask(0o077)
    KEYS.mkdir(mode=0o700,parents=True,exist_ok=True)
    if not DB.is_file():sys.exit('未找到本地 Codex 状态数据库，请先在这台电脑使用 Codex。')
    try:
        choose_account()
        if not rows():sys.exit('没有找到此账户的本地 Codex 会话。')
    except sqlite3.Error:sys.exit('此版本的 Codex 本地数据库不兼容，不能可靠区分账户，已停止。')
    if '--name' in sys.argv:
        name=machine.clean_name(sys.argv[sys.argv.index('--name')+1])[:40]
        if name:machine.write_private(KEYS/'name',name)
        device=machine.host_name()
    print('\nAgent Deck '+COMPANION_VERSION+'  ·  '+device+'  ·  '+machine.OS,flush=True)
    threading.Thread(target=system,daemon=True).start()
    preview=secrets.token_urlsafe(32);local=start('127.0.0.1',0,False)
    url='http://127.0.0.1:%s/#%s'%(local.server_port,preview)
    print('仅本机预览，链接请勿分享。\n'+url,flush=True)
    if '--browser' in sys.argv:
        import webbrowser
        webbrowser.open(url)
    if '--lan' in sys.argv or '--usb' in sys.argv:
        addr=machine.choose_address() if '--lan' in sys.argv else '127.0.0.1'
        machine.setup_tls()
        try:service=start(addr,18765,True)
        except OSError:sys.exit('此地址的端口 18765 已被占用或不可用。请检查是否已启动。')
        if (KEYS/'paired').is_file():
            old=(KEYS/'paired').read_text(encoding='ascii').strip()
            if re.fullmatch('[0-9a-f]{64}',old):phone=old
        paircode='%08d'%secrets.randbelow(10**8);until=time.time()+600
        print('\n手机输入地址  '+addr+'\n证书指纹  '+machine.fingerprint()+
              '\n一次性配对码  '+paircode+'   （10 分钟有效）',flush=True)
        if phone:print('已配对的手机可自动重连。成功配对新手机后旧连接失效。')
        if '--relay' in sys.argv:
            relay=True
            if not PORTABLE and hasattr(socketserver,'ThreadingUnixStreamServer'):
                if SOCK.exists():SOCK.unlink()
                hs=socketserver.ThreadingUnixStreamServer(str(SOCK),Hook);hs.daemon_threads=True
                threading.Thread(target=hs.serve_forever,daemon=True).start()
            local_start()
            threading.Thread(target=hookcheck,daemon=True).start()
            print('已启用手机问答和本机 Codex 终端双端处理。原桌面会话的操作仍按已信任的审批钩子处理。')
    print('按 Control + C 停止服务。',flush=True)
    try:threading.Event().wait()
    except KeyboardInterrupt:pass
    finally:
        if '--lan' in sys.argv or '--usb' in sys.argv:service.journal.stop()
        if relay:
            terminals.close()
            if not PORTABLE:SOCK.unlink(missing_ok=True)
            (KEYS/'relay.json').unlink(missing_ok=True)
if __name__=='__main__':main()
