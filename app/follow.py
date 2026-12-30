#!/usr/bin/env python3
"""Install or remove one Codex-local, tool-free status provider. Never use login items."""
import argparse
from pathlib import Path
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import link_state as state
import codex_process as proc
import machine

HOME=Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).expanduser().resolve()
CONFIG=HOME/'config.toml'
LABEL=state.MCP_NAME
MARK='# Codex Deck · follow Codex only'
ADDED_NL=' (inserted newline)'
END='# End Codex Deck'
ROOT=state.ROOT
TOMLI=state.APP/'vendor/tomli-2.2.1-py3-none-any.whl'
TOMLI_SHA256='cb55c73c5f4408779d0cf3eef9f762b9c9f147a77de7b258bef0a5628adc85cc'


def parse(data):
    try:
        import tomllib as toml
    except ImportError:
        # Python 3.9/3.10 can run offline, including installations without pip.
        if not TOMLI.is_file() or hashlib.sha256(TOMLI.read_bytes()).hexdigest()!=TOMLI_SHA256:
            raise ValueError('随包的 TOML 组件缺失或损坏，请重新完整解压。')
        if str(TOMLI) not in sys.path:sys.path.insert(0,str(TOMLI))
        import tomli as toml
    try:return toml.loads(data.decode('utf-8'))
    except (ValueError,TypeError,UnicodeError) as exc:
        raise ValueError('Codex 配置无法安全解析，保留原文件。') from exc


def registration():
    return dict(command=sys.executable,
                args=['-IB','-X','utf8',str(state.APP/'deck_mcp.py')],
                enabled=True,required=False,startup_timeout_sec=7)


def registered(data):
    servers=parse(data).get('mcp_servers',{})
    if not isinstance(servers,dict):raise ValueError('请先核对 Codex 的 MCP 配置。')
    return servers.get(LABEL)


def owned(old):
    if not isinstance(old,dict):return False
    args=old.get('args',[])
    return (isinstance(args,list) and args and args[-1]==str(state.APP/'deck_mcp.py')
            and set(old)<=set(registration()) and args[:-1]==registration()['args'][:-1])


def change(data,enable):
    original=parse(data)
    old=registered(data)
    if old is not None and not owned(old):
        raise ValueError('Codex 已有同名的其他配置，未覆盖。请在旧目录关闭联动后再启用。')
    if old==registration() and enable:return data
    if old is None and not enable:return data
    nl=b'\r\n' if b'\r\n' in data else b'\n'
    s=data
    if old is not None:
        marker=MARK.encode('utf-8')
        start=data.find(marker)
        end=data.find(END.encode(),start+1)
        if start<0 or end<start:
            raise ValueError('联动段已被手动改动。已保留配置，请在 Codex 的 MCP 设置核对 codex_deck_link。')
        end+=len(END.encode())
        if data[end:end+len(nl)]==nl:end+=len(nl)
        if (data.startswith((MARK+ADDED_NL).encode('utf-8'),start)
                and data[:start].endswith(nl) and end==len(data)):
            start-=len(nl)
        s=data[:start]+data[end:]
    expected=dict(original)
    servers=dict(expected.pop('mcp_servers',{}));servers.pop(LABEL,None)
    if enable:
        entry=registration()
        need_nl=bool(s and not s.endswith(b'\n'))
        block=[MARK+(ADDED_NL if need_nl else ''),'[mcp_servers.'+LABEL+']']
        for k,v in entry.items():block.append(k+' = '+json.dumps(v,ensure_ascii=False))
        block.append(END)
        if need_nl:s+=nl
        s+=nl.join(line.encode('utf-8') for line in block)+nl
        servers[LABEL]=entry
    actual=parse(s)
    if actual.pop('mcp_servers',{})!=servers or actual!=expected:
        raise ValueError('检测到其他配置可能被改变，已取消。')
    return s


def commit(enable):
    if CONFIG.is_symlink():raise ValueError('配置文件为链接，未改动。请在原 Codex 用户目录中设置。')
    before=CONFIG.read_bytes() if CONFIG.exists() else b''
    after=change(before,enable)
    if after==before:return False
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    tmp=HOME/('.deck-'+secrets.token_hex(10)+'.tmp')
    try:
        with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:
            f.write(after);f.flush();os.fsync(f.fileno())
        if CONFIG.is_symlink() or (CONFIG.read_bytes() if CONFIG.exists() else b'')!=before:
            raise ValueError('Codex 刚更新了配置，为保留其他设置，请重新运行。')
        os.replace(tmp,CONFIG)
    finally:tmp.unlink(missing_ok=True)
    return True


def select_settings(relay):
    import deck
    if not deck.DB.is_file():raise ValueError('请先用这台电脑上的 Codex 打开过本地会话，再执行一次设置。')
    try:
        deck.choose_account()
        if not deck.rows():raise ValueError('当前账户未找到可用的本地 Codex 会话。')
    except sqlite3.Error as e:raise ValueError('无法读取此版本的本机 Codex 状态库。') from e
    previous=state.settings()
    available=machine.addresses()
    addr=os.environ.get('CODEX_DECK_IP') or previous.get('address')
    if os.environ.get('CODEX_DECK_IP') and addr not in available:
        raise ValueError('指定地址不在本机局域网网卡列表中，请核对地址。')
    if addr not in available:
        if len(available)>1 and not sys.stdin.isatty():
            raise ValueError('检测到多张网卡，请在本机终端选择手机所在的局域网。')
        addr=machine.choose_address() if available else None
    if not (ROOT/'paired').exists() and not addr:raise ValueError('首次配对请先连接手机所在的局域网。')
    machine.setup_tls()
    return dict(entry=str(state.APP),home=str(HOME),enabled=True,relay=bool(relay),address=addr)


def configure(relay=True):
    state.private()
    cfg=select_settings(relay)
    with state.locked():
        now=state.session()
        if now and now.get('relay')!=cfg['relay']:
            raise ValueError('请先退出所有 Codex 工作窗口并停止原服务，再切换监控模式。')
        commit(True)
        state.write(state.CONFIG,cfg)
    print('已设置跟随 Codex。没有添加系统启动项。',flush=True)
    return cfg


def off():
    with state.locked():
        existing=state.read(state.CONFIG)
        if existing.get('enabled') and existing.get('entry')!=str(state.APP):
            raise ValueError('另一目录正在管理联动，请在原安装目录停用。')
        cfg=state.settings()
        commit(False)
        if cfg:state.write(state.CONFIG,dict(cfg,enabled=False))
    state.request_stop()
    print('已关闭 Codex 联动，保留手机配对和原有审批设置。')


def bind_desktops():
    attached=0
    for ref in proc.desktops():
        if state.attach(ref):attached+=1
    return attached


def pair():
    if not state.linked():raise ValueError('请先选 1 或 2 启用联动。')
    owner=proc.reference(os.getpid(),'setup')
    code='%08d'%secrets.randbelow(10**8)
    if not state.attach(owner,code):raise ValueError('无法启动配对。')
    try:
        runtime=state.wait_ready(18)
        print('手机打开「设置 → 管理电脑 → 添加电脑」。')
        print('手机输入地址  '+runtime['address']+'\n证书指纹  '+machine.fingerprint()+
              '\n一次性配对码  '+code+'  （10 分钟有效）',flush=True)
        print('核对指纹后再输入配对码。按 Ctrl+C 取消本次配对。',flush=True)
        start=time.monotonic()
        while time.monotonic()-start<600:
            d=state.session()
            if d.get('run')!=runtime['run']:raise ValueError('配对服务已关闭。')
            if d.get('paired_at'):
                print('已配对。以后使用原来的手机，不用重新输入配对码。',flush=True)
                bind_desktops()
                return
            if not d.get('pair'):break
            time.sleep(.4)
        print('本次配对窗口已结束。')
    finally:state.detach(owner)


def setup(relay,auto_pair=True):
    configure(relay)
    if not (ROOT/'paired').is_file():
        if not auto_pair:
            print('等待首次配对。请用 install.py pair 或本地 Pair 启动文件，按提示核对手机。')
            return
        pair()
    else:bind_desktops()
    if state.session() and state.summary()['hosts']:
        r=state.wait_ready()
        print('已连接正在运行的 Codex。关闭本设置窗口不会中断服务。')
        print('电脑地址  '+r['address'])
    else:
        print('配对已保存。打开 Codex 使用，退出后服务自动关闭。')


def status():
    s=state.summary()
    print('Agent Deck 0.13.2 · '+('已启用联动' if s['enabled'] else '未启用联动'))
    print('手机  '+('在线' if s['online'] else '已配对，暂时离线' if s['paired'] else '未配对'))
    print('服务  '+('已启动' if s['ready'] else '启动中' if s['running'] else '已停止'))
    if s['running']:
        print('生效的进程数  '+str(s['hosts']))
        host=state.session().get('address')
        if host:print('局域网地址  '+host)


def launch_desktop():
    if not state.linked() or not (ROOT/'paired').is_file():
        raise ValueError('请先运行一次「连接手机」或 Start 启动文件，选 2 完成设置。')
    if sys.platform=='darwin':
        subprocess.run(['/usr/bin/open','-b','com.openai.codex'],check=True)
    elif os.name=='nt':
        # Use the installed app's own launcher, never a modified executable.
        script="""$app=Get-StartApps | Where-Object { $_.AppID -like 'OpenAI.Codex_*!*' } | Select-Object -First 1
if (!$app) { exit 2 }
Start-Process explorer.exe -ArgumentList ('shell:AppsFolder\\'+$app.AppID)"""
        if subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True).returncode:
            return open_cli()
    elif shutil.which('codex-desktop'):
        subprocess.Popen(['codex-desktop'],start_new_session=True)
    else:return open_cli()
    end=time.monotonic()+24
    while time.monotonic()<end:
        if bind_desktops():
            state.wait_ready()
            print('Deck 已跟随 Codex 启动。可关闭这个窗口。')
            return
        time.sleep(.45)
    raise ValueError('没有识别到桌面应用。请在 Codex 打开一个本地会话，再查看联动状态。')


def open_cli():
    binary=shutil.which('codex')
    if not binary:raise ValueError('未找到 Codex，请先安装官方客户端或命令行。')
    import terminal
    cwd=terminal.select_folder(Path.cwd())
    child=subprocess.Popen([binary],cwd=cwd)
    host=proc.reference(child.pid,'cli')
    try:
        if host:state.attach(host)
        while True:
            try:return child.wait()
            except KeyboardInterrupt:
                if child.poll() is not None:return child.returncode
    finally:
        if host and child.poll() is not None:state.detach(host)


def main():
    parser=argparse.ArgumentParser(description='Deck 只跟随 Codex，不添加系统启动项。')
    parser.add_argument('action',choices=['enable','monitor','status','pair','stop','disable','open','attach'])
    parser.add_argument('--no-pair',action='store_true',help='完成配置，稍后在本机终端显示配对码')
    args=parser.parse_args()
    arg=args.action
    if arg in ('enable','monitor'):setup(arg=='enable',not args.no_pair)
    elif arg=='status':status()
    elif arg=='pair':pair()
    elif arg=='disable':off()
    elif arg=='open':return launch_desktop()
    elif arg=='attach':bind_desktops();status()
    elif arg=='stop':
        print('已停止本次服务。' if state.request_stop() else '当前没有服务在运行。')


if __name__=='__main__':
    try:sys.exit(main())
    except (KeyboardInterrupt,EOFError):sys.exit(130)
    except ValueError as e:sys.exit(str(e))
    except (OSError,subprocess.SubprocessError):sys.exit('无法完成设置，请检查 Codex、Python 和本机配对目录。')
