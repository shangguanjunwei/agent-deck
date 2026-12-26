#!/usr/bin/env python3
"""One local Codex app-server shared by the official Codex TUI and Agent Deck."""
import argparse
import contextlib
import os
from pathlib import Path
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
sys.path.insert(0,str(Path(__file__).resolve().parent))
import terminal_link
from local_link import storage,exchange


@contextlib.contextmanager
def linked_session():
    """The official TUI needs the relay before opening its own server."""
    import link_state as state
    ref=None
    try:
        cfg=state.settings()
        if cfg:
            if not cfg.get('relay'):raise ValueError('当前是只读模式。请在联动设置中选择 2。')
            ref=state.proc.reference(os.getpid(),'terminal')
            if not ref or not state.attach(ref):raise ValueError('请先完成手机配对。')
            state.wait_ready()
        yield
    finally:
        if ref:state.detach(ref)


def cli():
    for name in (shutil.which('codex'),Path.home()/'.local/bin/codex',
                 '/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'):
        if name and Path(name).is_file() and os.access(name,os.X_OK):
            return str(Path(name).resolve())
    raise ValueError('未找到已安装的 Codex 官方命令行。')


def local(action,token=None):
    out={}
    exchange(dict(kind='terminal',action=action,token=token),5,out.update)
    if not out.get('available' if action=='check' else 'attached'):
        raise ValueError('电脑端尚未启用终端双端处理。')
    return out


def preflight():
    if os.name=='nt':
        raise ValueError('此启动方式使用 Unix 套接字，需要 Mac 或 Linux。')
    binary=cli()
    terminal_link.endpoint(storage(),'0'*16)
    ready=local('check')
    if not ready.get('paired'):raise ValueError('请先在这台电脑配对手机。')
    reply=subprocess.run([binary,'--help'],capture_output=True,timeout=8,text=True)
    if reply.returncode or '--remote' not in reply.stdout or 'unix://' not in reply.stdout:
        raise ValueError('当前 Codex CLI 没有提供本机套接字连接。')
    print('Agent Deck '+ready['version']+'  ·  '+('手机在线' if ready['online'] else '手机暂时离线，仍可在终端处理'),flush=True)
    return binary


def stop(process):
    if process is None or process.poll() is not None:return
    process.terminate()
    try:process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill();process.wait(timeout=2)


def maintain(token,done):
    # The terminal remains usable when Deck is restarted. Re-attach only to
    # the socket this process created, leaving all other sessions alone.
    while not done.wait(4):
        try:local('attach',token)
        except (OSError,ValueError,KeyError):pass


@contextlib.contextmanager
def shared_server(binary,cwd,server_options=(),env=None):
    token=secrets.token_hex(8)
    path=terminal_link.endpoint(storage(),token)
    if path.exists() or path.is_symlink():raise ValueError('请重新启动终端。')
    url='unix://'+str(path)
    # No relay tickets, private keys, account information or approvals on argv.
    command=[binary,'app-server','--listen',url,'--enable','default_mode_request_user_input',
             '-c','approvals_reviewer="user"',*server_options]
    done=threading.Event();proc=None;worker=None;identity=None
    windows=terminal_link.PhoneWindows(storage(),token)
    windows.create()
    try:
        proc=subprocess.Popen(command,cwd=cwd,env=env,stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        end=time.monotonic()+15
        while not path.is_socket():
            if proc.poll() is not None or time.monotonic()>=end:
                raise ValueError('Codex 本机服务启动失败，请核对 Codex CLI 版本和本机配置。')
            time.sleep(.05)
        terminal_link.endpoint(storage(),token,True)
        identity=path.lstat()
        local('attach',token)
        worker=threading.Thread(target=maintain,args=(token,done),daemon=True)
        worker.start()
        yield url
    finally:
        done.set()
        if worker:worker.join(timeout=.4)
        stop(proc)
        windows.path.unlink(missing_ok=True)
        # A macOS alias may remain when its socket has already been removed.
        # Never remove a replacement entry or follow the alias for cleanup.
        if identity and identity.st_uid==os.getuid():
            with contextlib.suppress(FileNotFoundError):
                if os.path.samestat(identity,path.lstat()):path.unlink()


def project_path(value):
    path=Path(value).expanduser().resolve()
    if not path.is_dir():raise ValueError('项目文件夹不存在。')
    return path


def select_folder(default):
    print('请把项目文件夹拖入终端后按回车，直接回车使用以下目录。')
    print(str(default))
    raw=input('项目目录  ').strip()
    if not raw:return default
    if Path(raw).expanduser().is_dir():return project_path(raw)
    parts=shlex.split(raw)
    if len(parts)!=1:raise ValueError('请只选择一个文件夹。')
    return project_path(parts[0])


def run_tui(binary,cwd,server_options=(),tui_options=(),env=None):
    with shared_server(binary,cwd,server_options,env) as url:
        print('已连接本机 Codex。请在下方直接使用官方终端。输入 /quit 可退出。',flush=True)
        child=subprocess.Popen([binary,'--remote',url,'--cd',str(cwd),*tui_options],cwd=cwd,env=env)
        try:
            while True:
                try:return child.wait()
                except KeyboardInterrupt:
                    # The foreground terminal receives its own Ctrl+C.
                    if child.poll() is not None:return child.returncode
        finally:stop(child)


def main():
    parser=argparse.ArgumentParser(description='在 Codex 官方终端打开手机和电脑共用的新会话')
    parser.add_argument('--check',action='store_true',help='仅检查本机服务、配对和命令行支持')
    parser.add_argument('--pick',action='store_true',help='启动前选择项目目录')
    parser.add_argument('-C','--cd',default=os.getcwd(),help='项目目录')
    args=parser.parse_args()
    if os.name!='nt':os.umask(0o077)
    if args.check:
        preflight()
        print('Codex 官方终端可用。没有启动会话。')
        return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():raise ValueError('请在交互式终端中启动。')
    cwd=project_path(args.cd)
    if args.pick:cwd=select_folder(cwd)
    for sig in (signal.SIGHUP,signal.SIGTERM):
        signal.signal(sig,lambda *_:sys.exit(1))
    with linked_session():
        return run_tui(preflight(),cwd)


if __name__=='__main__':
    try:sys.exit(main())
    except (KeyboardInterrupt,EOFError):sys.exit(130)
    except ValueError as error:
        print(str(error),file=sys.stderr);sys.exit(2)
    except (OSError,KeyError,subprocess.SubprocessError):
        print('请先在电脑的 Deck 联动设置里选 2 并配对手机。',file=sys.stderr)
        sys.exit(3)
