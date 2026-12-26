"""Opt-in second client of the *same* private Codex app-server as the official TUI.

Only servers started by terminal.py use this transport. Ordinary desktop
sessions retain their own stock permission hook. No generic RPC proxy.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import threading
import time

import questions
from approval_window import PHONE_SECONDS

HERE = Path(__file__).resolve().parent
WHEEL = HERE/'vendor/websockets-15.0.1-py3-none-any.whl'
WHEEL_HASH = 'f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f'
COMMAND = 'item/commandExecution/requestApproval'
PATCH = 'item/fileChange/requestApproval'
INPUT = 'item/tool/requestUserInput'
PERMISSIONS = 'item/permissions/requestApproval'
ELICITATION = 'mcpServer/elicitation/request'
WAITING = {'waitingOnApproval', 'waitingOnUserInput'}
MAX_BYTES = 16 * 1024 * 1024


def transport():
    # Optional pure Python dependency. Nothing is downloaded or installed at runtime.
    if hashlib.sha256(WHEEL.read_bytes()).hexdigest() != WHEEL_HASH:
        raise OSError('WebSocket dependency mismatch')
    if str(WHEEL) not in sys.path:
        sys.path.insert(0, str(WHEEL))
    from websockets.sync.client import unix_connect
    return unix_connect


def endpoint(folder, token, existing=False):
    if os.name == 'nt' or not isinstance(token, str) or not re.fullmatch('[0-9a-f]{16}', token):
        raise ValueError('本机连接编号无效')
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError('请使用本用户的私有配对目录')
    path = folder/('cli-'+token+'.sock')
    if len(os.fsencode(path)) >= 103:
        raise OSError('私有目录路径过长')
    if existing:
        # macOS Codex publishes a symlink to its private short socket path.
        # Resolve the one documented layout only, and connect to that immutable
        # target instead of following a replaceable alias during the handshake.
        if path.is_symlink():
            if path.lstat().st_uid != os.getuid():
                raise OSError('连接所有者不匹配')
            dest=Path(os.readlink(path))
            allowed=Path('/tmp').resolve()/('codex-daemon-'+str(os.getuid()))
            if dest.parent!=allowed or not re.fullmatch('[a-f0-9]{64}',dest.name):
                raise OSError('非本机 Codex 私有连接')
            owner=allowed.lstat()
            if not stat.S_ISDIR(owner.st_mode) or owner.st_uid!=os.getuid() or owner.st_mode & 0o077:
                raise OSError('本机连接目录权限不正确')
            path=dest
        st = path.lstat()
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise OSError('本机连接不属于当前用户或权限不正确')
    return path


class PhoneWindows:
    """Volatile per-launch time limits. No commands, choices, answers or raw IDs.

    The launcher creates one private file and removes it on exit. A fresh Deck
    process can rejoin a running server without renewing the phone's authority.
    All changes within one service are serialized by the deck lock.
    """
    def __init__(self,folder,token):
        self.path=endpoint(folder,token).with_suffix('.limits')
        self.token=token

    def create(self):
        with os.fdopen(os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:
            f.write('{}')

    def identify(self,packet):
        p=packet['params']
        # Codex can issue a different JSON-RPC id when a client reconnects.
        scope=(self.token,packet['method'],p['threadId'],p['turnId'],p['itemId'],p.get('approvalId'))
        return hashlib.sha256(json.dumps(scope,ensure_ascii=True).encode('ascii')).hexdigest()

    def read(self):
        st=self.path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077
                or st.st_size>128*1024):raise OSError('invalid limits')
        table=json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(table,dict):raise ValueError('invalid limits')
        return table

    def save(self,table):
        from machine import write_private
        write_private(self.path,json.dumps(table,separators=(',',':'),allow_nan=False))

    def limits(self,key,deadline,allow_new=True):
        try:
            data=self.read()
            if key not in data and len(data)>=512:return 0,0
            if key not in data and not allow_new:
                data[key]=[0,0]
                self.save(data)
                return 0,0
            now=time.time();mono=time.monotonic()
            wall,until=data.get(key,(deadline,mono+max(0,deadline-now)))
            if not all(type(v) in (int,float) and math.isfinite(v) for v in (wall,until)):return 0,0
            # The earlier clock always wins. Restoring an old session cannot
            # extend its budget if the system clock changed during a disconnect.
            rest=min(deadline-now,wall-now,until-mono,PHONE_SECONDS)
            if rest<=0:return 0,0
            if key not in data:
                data[key]=[wall,until]
                self.save(data)
            return min(wall,deadline,now+rest),min(until,mono+rest)
        except (OSError,ValueError,TypeError,OverflowError):return 0,0

    def stop(self,key,resolved=False):
        try:
            data=self.read()
            if resolved:
                if key not in data:return True
                data.pop(key)
            else:data[key]=[0,0]
            self.save(data)
            return True
        except (OSError,ValueError,TypeError):return False


def plain(value, limit):
    return questions.valid_text(value,limit) and '\t' not in value and '\n' not in value


def patch_text(changes):
    if not isinstance(changes,list) or not changes or len(changes)>40:
        raise ValueError('Incomplete file changes')
    chunks=[]
    for entry in changes:
        name,kind,diff=entry['path'],entry['kind'],entry['diff']
        if not plain(name,2000) or not questions.valid_text(diff,2400):
            raise ValueError('Missing filename or diff')
        label={'add':'新增','delete':'删除','update':'修改'}[kind['type']]
        moved=kind.get('move_path') or kind.get('movePath')
        if moved is not None:
            if not plain(moved,2000):
                raise ValueError('Invalid target')
            name+=' → '+moved
        chunks.append(label+'  '+name+'\n'+diff)
    return '\n'.join(chunks)


def presentation(method, data, changes=None):
    """All-or-nothing display. Unsupported requests stay in the official client."""
    if method==INPUT:
        if data.get('isSecret') or data.get('is_secret') or data.get('sensitive'):
            raise ValueError('Sensitive form')
        fields=[];titles=[];ids=set()
        for q in data['questions']:
            name=q['id']
            if (not plain(name,160) or name in ids or q.get('isSecret') or q.get('is_secret') or q.get('sensitive')
                    or not questions.valid_text(q.get('question'),1600)):
                raise ValueError('Unsupported question')
            ids.add(name)
            labels=[];options=[]
            for opt in q.get('options') or []:
                value=opt['label']
                if not plain(value,320) or value in labels:
                    raise ValueError('Invalid option')
                labels.append(value)
                detail=opt.get('description') or ''
                if not isinstance(detail,str):
                    raise ValueError('Invalid option')
                options.append(value+(' · '+detail if detail and detail!=value else ''))
            title=q['question']
            if questions.SENSITIVE.search('\n'.join([title]+options)):
                raise ValueError('Sensitive question')
            titles.append(dict(title=title,options=options))
            fields.append((name,labels))
        return (dict(questions=questions.normalize(titles),kind='终端提问',nativeTerminal=True),
                dict(fields=fields))
    if method not in (COMMAND,PATCH):
        raise ValueError('Unsupported server request')
    reason=data.get('reason') or '无附加说明'
    if not questions.valid_text(reason,2100):
        raise ValueError('Invalid reason')
    if method==COMMAND:
        if (data.get('kind','command')!='command' or data.get('environmentId') not in (None,'local')
                or data.get('networkApprovalContext') is not None
                or data.get('additionalPermissions') is not None or data.get('proposedNetworkPolicyAmendments')
                or not plain(data.get('cwd'),2048) or not questions.valid_text(data.get('command'),2400)):
            raise ValueError('Unsupported approval type')
        choices=data.get('availableDecisions')
        if choices is None:
            choices=['accept','decline']
        if not isinstance(choices,list) or 'accept' not in choices:
            raise ValueError('No single-use accept')
        reject='decline' if 'decline' in choices else 'cancel' if 'cancel' in choices else None
        if not reject:raise ValueError('No rejection available')
        kind='命令'
        text='目录  '+data['cwd']+'\n说明  '+reason+'\n命令  '+data['command']
    else:
        if data.get('grantRoot') is not None:
            raise ValueError('Additional write access')
        kind='文件补丁'
        reject='decline'
        text='说明  '+reason+'\n'+patch_text(changes)
    if reject=='cancel':
        text='注意  点「中断本轮」会停止当前任务。\n'+text
    if not questions.valid_text(text,2400) or questions.SENSITIVE.search(text):
        raise ValueError('Must show full operation')
    return (dict(kind=kind,text=text,nativeTerminal=True,cancelTurn=reject=='cancel'),dict(reject=reject))


def rpc_answer(spec, value):
    # Never grant a session, change policy, widen permissions or send "pass".
    if 'fields' in spec:
        fields=spec['fields']
        if not isinstance(value,list) or len(value)!=len(fields):
            raise ValueError('Partial answer')
        result={}
        for (ident,labels),entry in zip(fields,value):
            n=entry['choice']
            if n is not None:
                if type(n)!=int or not 1<=n<=len(labels):raise ValueError('Invalid selection')
                text=labels[n-1]
            else:
                text=entry['answer']
                if not questions.valid_text(text,1024):raise ValueError('Invalid text')
            result[ident]={'answers':[text]}
        return dict(answers=result)
    if value=='allow':return dict(decision='accept')
    if value=='deny' and spec.get('reject') in ('decline','cancel'):
        return dict(decision=spec['reject'])
    raise ValueError('Not an explicit one-time decision')


class Hub:
    """The local authenticated launcher supplies a random socket basename, never a URL."""
    def __init__(self,deck):
        self.deck=deck
        self.channels={}
        self.guard=threading.Lock()

    def access(self,h):
        if os.name=='nt':return {'error':'需要支持 Unix 套接字的 Mac 或 Linux。'}
        if h.get('action')=='check':
            return dict(available=True,version=self.deck.COMPANION_VERSION,paired=bool(self.deck.phone),
                        online=self.deck.phone_online())
        if h.get('action')!='attach':return {'error':'仅可连接本机 Codex 终端。'}
        token=h.get('token')
        try:path=endpoint(self.deck.KEYS,token,True)
        except (OSError,ValueError,TypeError):
            return {'error':'本机终端的私有连接无效。'}
        with self.guard:
            channel=self.channels.get(token)
            if not channel or channel.closed.is_set():
                if len(self.channels)>=24:return {'error':'本机终端数量已达上限。'}
                channel=Channel(self,token,path)
                self.channels[token]=channel
                channel.start()
        if not channel.ready.wait(6) or channel.closed.is_set():
            return {'error':'没有连接到这个终端的 Codex 服务。'}
        return dict(attached=True,version=self.deck.COMPANION_VERSION)

    def owns(self,tid):
        with self.guard:
            return any(c.ready.is_set() and not c.closed.is_set() and tid in c.live_flags for c in self.channels.values())

    def input_waiting(self,tid):
        with self.guard:
            flags=[c.live_flags.get(tid) for c in self.channels.values()
                   if c.ready.is_set() and not c.closed.is_set()]
        known=[f for f in flags if f is not None]
        return any('waitingOnUserInput' in f for f in known) if known else None

    def close(self):
        with self.guard:channels=list(self.channels.values())
        for channel in channels:
            channel.closed.set()
        for channel in channels:
            channel.join(timeout=1.2)


class Channel(threading.Thread):
    def __init__(self,hub,token,path):
        super().__init__(daemon=True,name='deck-native')
        self.hub=hub;self.deck=hub.deck;self.token=token;self.path=path
        self.ready=threading.Event();self.closed=threading.Event()
        self.requests={};self.calls={};self.attached=set();self.joining=set();self.threads=set()
        self.pending_files={};self.live_flags={};self.changes={}
        self.sendlock=threading.Lock()
        self.stream=None
        self.serial=0
        self.retries={};self.staged={}
        self.windows=PhoneWindows(self.deck.KEYS,token)

    def send(self,packet):
        with self.sendlock:
            if self.closed.is_set():raise OSError('closed')
            self.stream.send(json.dumps(packet,ensure_ascii=False,separators=(',',':')))

    def rpc(self,method,params,scope=None):
        self.serial+=1
        tag='deck-'+str(self.serial)
        self.calls[tag]=(method,scope)
        self.send(dict(id=tag,method=method,params=params))

    def join_thread(self,tid):
        if not tid or tid in self.attached or tid in self.joining:return
        self.joining.add(tid)
        self.rpc('thread/resume',dict(threadId=tid,excludeTurns=True),tid)

    def status(self,tid,status):
        if not tid:return
        if status.get('type')!='active':
            self.live_flags.pop(tid,None)
            self.retries.pop(tid,None)
            self.finish_thread(tid)
            return
        flags=set(status.get('activeFlags') or [])
        self.live_flags[tid]=flags
        # File changes are emitted with item/started *before* the permission
        # request. Pending edits may not yet exist in persisted item history.
        self.join_thread(tid)
        if not flags & WAITING:
            self.finish_thread(tid)

    def result(self,packet):
        name,scope=self.calls.pop(packet.get('id'),('',None))
        result=packet.get('result') or {}
        if name=='initialize':
            if 'error' in packet:raise OSError('initialize failed')
            self.send({'method':'initialized'})
            self.rpc('thread/loaded/list',dict(limit=100))
        elif name=='thread/loaded/list':
            for tid in result.get('data',[]):
                self.threads.add(tid)
                self.rpc('thread/read',dict(threadId=tid,includeTurns=False),tid)
            self.ready.set()
        elif name=='thread/read':
            obj=result.get('thread') or {}
            if obj.get('id')==scope:self.status(scope,obj.get('status') or {})
        elif name=='thread/resume':
            self.joining.discard(scope)
            if (result.get('thread') or {}).get('id')==scope:
                self.attached.add(scope)
                self.retries.pop(scope,None)
            elif scope in self.live_flags:
                count=self.retries.get(scope,(0,0))[0]+1
                self.retries[scope]=(count,time.monotonic()+min(3,.25*count))
        elif name=='thread/items/read':
            packet=self.pending_files.pop(scope,None)
            if not packet:return
            ident=packet['params']['itemId']
            item=next((i for i in (result.get('data') or []) if i.get('type')=='fileChange'
                       and i.get('id')==ident and i.get('status')=='inProgress'),None)
            self.register(packet,item.get('changes') if item else None)

    def incoming(self,packet):
        name=packet.get('method')
        if not name:return self.result(packet)
        p=packet.get('params') or {}
        tid=p.get('threadId')
        if name=='thread/started':
            thread=p.get('thread',{})
            if thread.get('id'):
                self.threads.add(thread['id'])
                self.status(thread['id'],thread.get('status') or {})
        elif name=='thread/status/changed':
            if tid:
                self.threads.add(tid)
                self.status(tid,p['status'])
        elif name in ('thread/closed','thread/archived'):
            self.finish_thread(tid)
            self.threads.discard(tid);self.live_flags.pop(tid,None)
            self.attached.discard(tid);self.joining.discard(tid);self.retries.pop(tid,None)
        elif name in ('item/started','item/completed') and tid:
            item=p.get('item') or {}
            if item.get('type')=='fileChange':
                address=(tid,p.get('turnId'),item.get('id'))
                if name=='item/completed':
                    self.changes.pop(address,None)
                elif item.get('status')=='inProgress' and len(self.changes)<100:
                    try:
                        changes=item['changes']
                        if len(patch_text(changes))<=2400:self.changes[address]=changes
                    except (ValueError,KeyError,TypeError,AttributeError):pass
        elif name=='turn/completed':
            self.finish_thread(tid,(p.get('turn') or {}).get('id'))
        elif name=='serverRequest/resolved':
            key=(tid,p.get('requestId'))
            self.pending_files.pop(key,None)
            self.staged.pop(key,None)
            self.finish(key,True)
        elif name in (COMMAND,PATCH,INPUT,PERMISSIONS,ELICITATION) and type(packet.get('id')) in (int,str):
            if name in (PERMISSIONS,ELICITATION):
                # Never pass authentication challenges, URLs, access details
                # or arbitrary third-party forms to the phone or a retry buffer.
                p=dict(threadId=tid,turnId=p.get('turnId'),startedAtMs=p.get('startedAtMs'),
                       itemId=p.get('itemId') or ('remote-'+str(packet['id'])))
                packet=dict(method=name,id=packet['id'],params=p)
            if not tid or tid not in self.threads or not p.get('turnId') or not p.get('itemId'):return
            key=(tid,packet['id'])
            if key in self.requests or key in self.pending_files or key in self.staged:return
            if name in (COMMAND,PATCH):
                # Capture this before waiting for patch contents or a database commit.
                packet=dict(packet,phoneAtArrival=self.deck.phone_online())
            if name==PATCH:
                changes=self.changes.pop((tid,p['turnId'],p['itemId']),None)
                if changes:return self.register(packet,changes)
                self.pending_files[key]=packet
                self.rpc('thread/items/read',dict(threadId=tid,turnId=p['turnId'],itemIds=[p['itemId']]),key)
            else:self.register(packet)

    def register(self,packet,changes=None,retry_until=None):
        d=self.deck;p=packet['params'];key=(p['threadId'],packet['id'])
        # The server can emit the request before the first turn has been
        # persisted. Retry the read only, never the response or a resolved RPC.
        try:
            row=next((r for r in d.rows() if r[0]==key[0]),None)
            active=row and d.current(row,p['turnId'])
        except (OSError,sqlite3.Error):
            active=False
        if not active:
            if retry_until is None:retry_until=time.monotonic()+4
            if time.monotonic()<retry_until and len(self.staged)<32:
                self.staged[key]=(packet,changes,retry_until)
            return
        try:
            view,spec=presentation(packet['method'],p,changes)
        except (ValueError,KeyError,TypeError,AttributeError):
            # Show only a generic reminder for secrets, missing patch data
            # and approvals that require a richer decision in the terminal.
            view,spec={},None
        wall=time.time();stamp=p.get('startedAtMs')
        if type(stamp)==int and stamp>0:wall=min(wall,stamp/1000)
        deadline=wall+PHONE_SECONDS
        rid=secrets.token_hex(16)
        is_input=packet['method'] in (INPUT,ELICITATION)
        scope=self.windows.identify(packet)
        with d.lock:
            if len(d.pending)+len(d.on_desktop)>=100 or key in self.requests or self.closed.is_set():return
            eligible=packet.get('phoneAtArrival',True) if packet['method'] in (COMMAND,PATCH) else True
            deadline,until=self.windows.limits(scope,deadline,allow_new=eligible)
            if not spec or deadline<=time.time():
                view=dict(kind='终端提问' if is_input else '终端审批',nativeTerminal=True,
                          terminalOnly=not spec,nativeQuestion=is_input,desktopOnly=True,
                          text='请在电脑的 Codex 终端查看完整内容并处理。')
                if deadline==0:view['silent']=True
            view.update(id=rid,expires=int(deadline))
            req=dict(thread=row[0],turn=p['turnId'],event=threading.Event(),answer=None,ack=threading.Event(),
                     delivered=False,view=view,call=p['itemId'],retired=threading.Event(),
                     name=d.machine.clean_name(row[1] or row[2] or '未命名会话')[:54],deadline=deadline,
                     until=until,channel=self,request_key=key,scope=scope,spec=spec,submitted=False,
                     native_input=is_input)
            self.requests[key]=req
            if view.get('desktopOnly'):self.desktop_only(req)
            else:d.pending[rid]=req

    def desktop_only(self,r):
        d=self.deck;rid=r['view']['id']
        view=d.desktop_view(r['view'])
        if r['native_input']:
            view.pop('questions',None)
            view.update(nativeQuestion=True,text='请在电脑的 Codex 终端查看问题并回答。')
        d.on_desktop[rid]=dict(thread=r['thread'],turn=r['turn'],call=r['call'],
                               view=view,native_input=r['native_input'])
        r['answer']='pass';r['event'].set();r['ack'].set()

    def relinquish(self,r):
        # The original request is already visible on the computer. Don't send
        # any JSON-RPC response for a handoff, expiry or disconnection.
        d=self.deck;rid=r['view']['id']
        with d.lock:
            if d.pending.get(rid) is not r or r['retired'].is_set() or r['submitted']:return False
            saved=self.windows.stop(r['scope'])
            d.pending.pop(rid,None)
            self.desktop_only(r)
            return saved

    def respond(self,r):
        d=self.deck;key=r['request_key'];rid=r['view']['id']
        if r['answer']=='pass':return self.relinquish(r)
        try:
            row=next((row for row in d.rows() if row[0]==r['thread']),None)
            if not row or not d.valid_turn(row,r):
                self.finish(key,False)
                return False
            body=rpc_answer(r['spec'],r['answer'])
            with d.lock:
                if (self.requests.get(key) is not r or d.pending.get(rid) is not r or
                        r['retired'].is_set() or r['submitted'] or self.closed.is_set() or d.expired(r)):
                    return False
                if not self.windows.stop(r['scope']):
                    d.pending.pop(rid,None)
                    self.desktop_only(r)
                    return False
                r['submitted']=True
            self.send(dict(id=key[1],result=body))
        except Exception:
            # Fail on the safe side. Never retry a decision with an uncertain outcome.
            self.finish(key,False)
            return False
        if r['ack'].wait(3):return r['delivered']
        # An unacknowledged response must never be retried by the phone.
        with d.lock:
            if self.requests.get(key) is r and d.pending.get(rid) is r:
                d.pending.pop(rid,None)
                self.desktop_only(r)
        return False

    def finish(self,key,resolved):
        d=self.deck
        with d.lock:
            r=self.requests.pop(key,None)
            if not r:return
            if resolved:self.windows.stop(r['scope'],resolved=True)
            rid=r['view']['id']
            d.pending.pop(rid,None)
            d.on_desktop.pop(rid,None)
            r['retired'].set()
            r['delivered']=bool(resolved and r['submitted'])
            r['ack'].set()

    def finish_thread(self,tid,turn=None):
        for address in list(self.changes):
            if address[0]==tid and (not turn or address[1]==turn):self.changes.pop(address,None)
        for key,packet in list(self.pending_files.items()):
            if key[0]==tid and (not turn or packet['params'].get('turnId')==turn):
                self.pending_files.pop(key,None)
        for key,(packet,_,_) in list(self.staged.items()):
            if key[0]==tid and (not turn or packet['params'].get('turnId')==turn):
                self.staged.pop(key,None)
        for key,r in list(self.requests.items()):
            if key[0]==tid and (not turn or r['turn']==turn):self.finish(key,False)

    def maintain(self):
        for key,entry in list(self.staged.items()):
            self.staged.pop(key,None)
            self.register(*entry)
        for tid,(count,when) in list(self.retries.items()):
            if time.monotonic()>=when and count<=5:self.join_thread(tid)
        for key,r in list(self.requests.items()):
            if r['retired'].is_set():self.finish(key,False)
            elif self.deck.expired(r) and not r['event'].is_set():self.relinquish(r)

    def run(self):
        try:
            connect=transport()
            with connect(str(self.path),uri='ws://localhost/',open_timeout=4,close_timeout=.5,
                         compression=None,max_size=MAX_BYTES,ping_interval=20,ping_timeout=20) as stream:
                self.stream=stream
                self.rpc('initialize',dict(clientInfo=dict(name='codex_deck',title='Agent Deck',version=self.deck.COMPANION_VERSION),
                                           capabilities=dict(experimentalApi=True)))
                next_tick=time.monotonic()+.5
                while not self.closed.is_set():
                    try:
                        msg=stream.recv(timeout=.5)
                        packet=json.loads(msg)
                        if isinstance(packet,dict):self.incoming(packet)
                    except TimeoutError:pass
                    if time.monotonic()>=next_tick:
                        self.maintain();next_tick=time.monotonic()+.5
        except Exception:
            # No RPC payloads, tool text, titles or answers go to the service log.
            pass
        finally:
            self.closed.set();self.ready.set()
            for key in list(self.requests):self.finish(key,False)
            with self.hub.guard:
                if self.hub.channels.get(self.token) is self:self.hub.channels.pop(self.token,None)
