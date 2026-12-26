"""Private, per-user state for Codex-bound Deck. No startup job, schedule or login agent."""
import contextlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time

import codex_process as proc
from local_link import storage

APP=Path(__file__).resolve().parent
ROOT=storage()
CONFIG=ROOT/'follow.json'
RUN=ROOT/'follow-live.json'
LOCK=ROOT/'follow.lock'
MCP_NAME='codex_deck_link'


def private():
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.name!='nt':
        info=ROOT.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise OSError('配对目录必须由当前用户独占。')


def read(path):
    try:
        if path.is_symlink():raise OSError('不接受链接状态文件。')
        x=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(x,dict):raise ValueError('无效的状态文件。')
        return x
    except FileNotFoundError:return {}


def write(path,values):
    from machine import write_private
    write_private(path,json.dumps(values,ensure_ascii=False,separators=(',',':')))


@contextlib.contextmanager
def locked():
    private()
    if LOCK.is_symlink():raise OSError('无效的锁文件。')
    with os.fdopen(os.open(LOCK,os.O_CREAT|os.O_RDWR,0o600),'r+b',buffering=0) as f:
        if os.name=='nt':
            import msvcrt
            if not os.fstat(f.fileno()).st_size:f.write(b'0')
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_LOCK,1)
            try:yield
            finally:
                f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX)
            try:yield
            finally:fcntl.flock(f,fcntl.LOCK_UN)


def settings():
    s=read(CONFIG)
    if s.get('entry')!=str(APP) or s.get('enabled') is not True:return {}
    return s


def session():
    d=read(RUN)
    return d if proc.alive(d.get('worker')) else {}


def linked():
    return bool(settings())


def safe_env():
    allow={'HOME','PATH','USER','LOGNAME','LANG','LC_ALL','LC_CTYPE','TMP','TEMP','TMPDIR','SHELL',
           'SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','USERPROFILE','LOCALAPPDATA','APPDATA','PROGRAMDATA',
           'PROGRAMFILES','PROGRAMFILES(X86)','COMMONPROGRAMFILES','HOMEDRIVE','HOMEPATH','SYSTEMDRIVE',
           'USERNAME','PSMODULEPATH'}
    env={k:v for k,v in os.environ.items() if k.upper() in allow}
    # Isolate service descendants from the calling conversation.
    env.update(CODEX_DECK_DIR=str(ROOT),CODEX_DECK_INTERNAL='1',PYTHONUTF8='1')
    return env


def start_worker(cfg):
    cmd=[sys.executable,'-IB','-X','utf8',str(APP/'link_service.py')]
    env=safe_env()
    env['CODEX_HOME']=cfg['home']
    if os.name=='nt':
        flags=dict(creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
    else:flags=dict(start_new_session=True)
    child=subprocess.Popen(cmd,env=env,cwd=APP,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,close_fds=True,**flags)
    ref=proc.reference(child.pid,'service')
    if not ref:
        if child.poll() is None:child.terminate()
        raise OSError('启动服务失败。')
    return dict(worker=ref,run=secrets.token_hex(12),owners=[],status='starting',
                relay=cfg['relay'],started=int(time.time()))


def owners(d):
    return [v for v in d.get('owners',[]) if proc.alive(v)]


def attach(owner,code=None):
    """Register the owning application, not every window or every individual task."""
    if not proc.alive(owner):return False
    deadline=time.monotonic()+5
    while True:
        with locked():
            cfg=settings()
            if not cfg:return False
            if owner.get('kind')!='setup' and not (ROOT/'paired').is_file():return False
            d=session()
            if not d.get('stopping'):
                if not d:d=start_worker(cfg)
                active=owners(d)
                if owner not in active:active.append(owner)
                d['owners']=active
                if code:
                    import hashlib
                    if not re.fullmatch(r'[0-9]{8}',code):raise ValueError('配对码无效。')
                    d['pair']=dict(digest=hashlib.sha256(code.encode('ascii')).hexdigest(),
                                   until=int(time.time())+600,owner=owner)
                    d.pop('paired_at',None)
                write(RUN,d)
                return True
        if time.monotonic()>deadline:raise OSError('旧服务仍在退出，请稍后重试。')
        time.sleep(.1)


def detach(owner):
    if not RUN.is_file():return
    with locked():
        d=session()
        if not d:return
        d['owners']=[v for v in owners(d) if v!=owner]
        if d.get('pair',{}).get('owner')==owner:d.pop('pair',None)
        write(RUN,d)


def request_stop(timeout=7):
    with locked():
        d=session()
        if not d:return False
        d['stopping']=True;write(RUN,d)
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if session().get('run')!=d['run']:return True
        time.sleep(.1)
    raise ValueError('服务仍在退出，请稍后核对状态。')


def wait_ready(timeout=12):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        state=session()
        if state.get('status')=='ready' and not state.get('stopping'):return state
        if not state:break
        time.sleep(.12)
    state=session()
    message={'network':'没有可用的局域网地址，联网后将重试。','busy':'局域网端口已被占用，请关闭旧版服务。',
             'database':'请先在本机 Codex 打开本地会话。','setup':'请检查配对资料和证书。'}
    raise ValueError(message.get(state.get('status'),'服务未就绪，请检查联动设置。'))


def summary():
    cfg=settings();d=session()
    last=d.get('last',0)
    return {'enabled':bool(cfg),'running':bool(d),'ready':d.get('status')=='ready' and not d.get('stopping'),
            'paired':(ROOT/'paired').is_file(),'online':bool(last and 0<=time.time()-last<9),
            'mode':('reply' if cfg.get('relay') else 'monitor') if cfg else 'disabled',
            'hosts':len(owners(d)) if d else 0}
