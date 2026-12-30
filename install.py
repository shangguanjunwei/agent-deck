#!/usr/bin/env python3
"""Install Agent Deck for one OS user. No package manager, shell eval or login job."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
MARKER = '.agent-deck-managed'
VERSION = '0.18.0'
RUNTIME = (
    'approval_window.py ask.py check_hooks.py codex_process.py companion.py connection_log.py '
    'deck.py deck_mcp.py desktop.py follow.py handoff.py install_skill.py link_service.py link_state.py '
    'local_link.py machine.py native_questions.py permission.py portable questions.py terminal.py terminal_link.py '
    'ui/deck.css ui/deck.js ui/index.html codex-deck-ask/SKILL.md codex-deck-ask/agents/openai.yaml '
    'codex-deck-ask/scripts/ask.py codex-deck-ask/scripts/local_link.py vendor/tomli-2.2.1-py3-none-any.whl '
    'vendor/tomli-LICENSE.txt vendor/websockets-15.0.1-py3-none-any.whl vendor/websockets-LICENSE.txt'
).split()
PAYLOAD = ['install.py', 'LICENSE', 'README.md', 'THIRD_PARTY_NOTICES.md', 'AGENTS.md']
PAYLOAD += ['app/' + p for p in RUNTIME]
PAYLOAD += [prefix + '-' + platform for prefix in ('Start', 'Pair')
            for platform in ('macOS.command', 'Windows.cmd', 'Linux.sh')]
PAYLOAD += ['Open-Codex.command', 'Open-Codex.sh', 'Open-Codex.cmd']
PAYLOAD += ['Codex-Terminal.command', 'Codex-Terminal.sh', 'docs/INSTALL.md', 'docs/ANDROID.md',
            'docs/images/dashboard.png', 'docs/images/trends.png', 'docs/images/approval.png', 'docs/images/pairing.png']


def default_directory():
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local') / 'AgentDeck'
    return Path.home() / '.local' / 'share' / 'agent-deck'


def check_files():
    for name in PAYLOAD:
        f = SOURCE / name
        if f.is_symlink() or not f.is_file() or SOURCE not in f.resolve().parents:
            raise ValueError('缺少文件或文件位置异常，请完整解压发行包。' + name)


def registered_folder(follow):
    if follow.CONFIG.is_symlink():
        raise ValueError('Codex 配置为链接，未作更改。请先核对 CODEX_HOME。')
    if not follow.CONFIG.exists():
        return None
    existing = follow.registered(follow.CONFIG.read_bytes())
    if existing is None:
        return None
    args = existing.get('args') if isinstance(existing, dict) else None
    if not isinstance(args, list) or not args or not isinstance(args[-1], str):
        raise ValueError('发现同名 MCP 配置，未覆盖。')
    if args[:-1] != follow.registration()['args'][:-1] or set(existing) - set(follow.registration()):
        raise ValueError('已有自定义 MCP 配置，请在原安装位置核对，未作更改。')
    file = Path(args[-1])
    if not file.is_absolute() or file.name != 'deck_mcp.py':
        raise ValueError('同名 MCP 指向其他程序，未覆盖。')
    return file.parent


def preflight(dest, args):
    # Import the checked-out source only for read-only discovery. The actual
    # config writer runs from the final location so Codex never points to /tmp.
    sys.path.insert(0, str(SOURCE / 'app'))
    import deck
    import follow
    import link_state as state
    import machine
    problems = []
    old = registered_folder(follow)
    cfg = state.read(state.CONFIG)
    for path in (old, Path(cfg['entry']) if cfg.get('enabled') and cfg.get('entry') else None):
        if path and path.resolve() != dest / 'app':
            problems.append('已有安装位于 ' + str(path) + '。请按 docs/INSTALL.md 的原路径升级步骤操作。')
            break
    if (old or cfg.get('enabled')) and cfg.get('home') and Path(cfg['home']).resolve() != follow.HOME:
        problems.append('已配置的 Codex 用户目录不同，请核对 CODEX_HOME。')
    addresses = machine.addresses()
    ip = args.ip or os.environ.get('CODEX_DECK_IP')
    if ip and ip not in addresses:
        problems.append('指定的 IP 不在本机局域网地址中。')
    if not addresses and not (state.ROOT / 'paired').is_file():
        problems.append('需要与手机在同一可信局域网内的 IPv4 地址。')
    running = bool(state.session())
    if running and args.monitor_only and cfg.get('relay'):
        problems.append('切换模式前请先退出参与联动的 Codex。')
    if state.ROOT.is_symlink() or any((state.ROOT/p).is_symlink()
                                      for p in ('key.pem','cert.pem','paired','anchor','follow.json')):
        problems.append('配对目录或文件存在符号链接，请核对原有安装。')
    selected = ip or (cfg.get('address') if cfg.get('address') in addresses else None)
    account_count = 0
    if not deck.DB.is_file():
        problems.append('未找到本机 Codex 状态库。请先打开本地会话并检查 CODEX_HOME。')
    else:
        try:
            with contextlib.closing(deck.connect(deck.DB)) as db:
                db.execute('select id, name, title, rollout_path, updated_at, cwd, approval_mode from threads limit 0')
                account_count = db.execute(
                    "select count(*) from (select 1 from threads where archived=0 and "
                    "attached_thread_parent_id is null and source in ('vscode','cli','appServer') "
                    "group by creator_user_id,creator_account_id)").fetchone()[0]
            if not account_count:
                problems.append('请先在当前账户打开本地 Codex 会话。')
            elif deck.ANCHOR and not deck.rows():
                problems.append('找不到已保存账户的可见会话。请先核对账户和 CODEX_HOME。')
        except sqlite3.Error:
            problems.append('无法读取 Codex 本地状态库，请核对版本和文件权限。')
    if args.account is not None:
        if deck.ANCHOR:
            problems.append('已保存账户，不能用 --account 覆盖。')
        if not 1 <= args.account <= account_count:
            problems.append('账户序号无效。')
    has_key = (state.ROOT / 'key.pem').is_file()
    if has_key != (state.ROOT / 'cert.pem').is_file() or (
            (state.ROOT/'paired').is_file() and not has_key):
        problems.append('电脑配对证书和私钥不完整，请恢复原文件。')
    if not has_key and not shutil.which('openssl') and os.name != 'nt':
        problems.append('首次配对需要 openssl。')
    info = dict(version=VERSION, platform=machine.OS, python=sys.version.split()[0],
                monitor_only=bool(args.monitor_only or cfg.get('relay') is False),
                target=str(dest), registered=bool(old), paired=(state.ROOT/'paired').is_file(),
                codex_cli=bool(shutil.which('codex')), accounts=account_count,
                choose_account=bool(account_count > 1 and not deck.ANCHOR and not args.account),
                addresses=addresses, choose_address=bool(len(addresses) > 1 and not selected),
                running=running, problems=problems)
    return info


def deploy(dest, upgrade, info):
    if dest == SOURCE:
        return
    if SOURCE in dest.parents or dest in SOURCE.parents:
        raise ValueError('请将安装目录和下载目录分开。')
    if dest.exists() and (not dest.is_dir() or dest.is_symlink()):
        raise ValueError('目标必须是当前用户独占的普通目录。')
    existing = dest.is_dir() and any(dest.iterdir())
    if existing:
        marker = dest / MARKER
        owned = (marker.is_file() and not marker.is_symlink()
                 and marker.read_text(encoding='utf-8').startswith('agent-deck '))
        legacy = (info['registered'] and (dest / 'app/portable').is_file()
                  and (dest / 'app/portable').read_text(encoding='utf-8').startswith('Codex Deck ')
                  and (dest / 'Start-macOS.command').is_file())
        if not (owned or legacy) or (dest / '.git').exists():
            raise ValueError('保留已有目录。请选择空目录，或在正式安装目录中操作。')
        if os.name != 'nt' and (dest.stat().st_uid != os.getuid() or dest.stat().st_mode & 0o022):
            raise ValueError('安装目录应归当前用户所有，且其他用户不可写。')
        if owned and all((dest/p).is_file() and not (dest/p).is_symlink() and dest in (dest/p).resolve().parents
                         and (dest/p).read_bytes() == (SOURCE/p).read_bytes() for p in PAYLOAD):
            return
        if not upgrade:
            raise ValueError('已有不同版本。核对目标后使用 install --upgrade，旧目录将备份。')
        if info['running']:
            raise ValueError('旧服务正在使用中。处理完请求并退出对应 Codex 进程后再升级。')
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = Path(tempfile.mkdtemp(prefix='.agent-deck-stage-', dir=dest.parent))
    backup = None
    try:
        for name in PAYLOAD:
            out = stage / name
            out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.copyfile(SOURCE / name, out)
            if os.name != 'nt':
                out.chmod(0o700 if out.suffix in ('.sh','.command') else 0o600)
        (stage / MARKER).write_text('agent-deck ' + VERSION + '\n', encoding='utf-8')
        if existing:
            backup = Path(tempfile.mkdtemp(prefix=dest.name + '-backup-', dir=dest.parent)) / dest.name
            dest.rename(backup)
            print('保留旧版目录', backup, flush=True)
        elif dest.exists():
            dest.rmdir()  # Fails closed if another process changed this directory.
        try:
            stage.rename(dest)
        except OSError:
            if backup and not dest.exists():
                backup.rename(dest)
            raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def session_report(title):
    """Compare reports for the paired account using local, read-only data."""
    from collections import Counter
    sys.path.insert(0, str(SOURCE / 'app'))
    import deck
    import link_state
    cfg = link_state.read(link_state.CONFIG)
    if not cfg.get('home') or not deck.ANCHOR:
        raise ValueError('未找到当前用户的 Agent Deck 配对账户。')
    deck.HOME = Path(cfg['home']).expanduser().resolve()
    deck.DB = deck.HOME / 'state_5.sqlite'
    deck.HISTORY = deck.HOME / 'thread_history_1.sqlite'
    issues = set()
    try:
        rows = deck.rows()
        exported = deck.snapshot(native=False, client_version=24, diagnostic=issues.add)
    except (sqlite3.Error, OSError) as exc:
        code = 'index_' + deck.read_fault(exc)
        raise ValueError(code + '  ' + deck.connection_log.LABELS[code]) from None
    cards = {c['id']: c for c in exported['items']}
    counts = Counter()
    different = Counter()
    matches = []
    for tid, name, heading, path, *_ in rows:
        if title and title.casefold() not in (name or heading or '').casefold():
            continue
        card = cards.get(deck.key(tid), {})
        status = card.get('status', 'absent')
        counts[status] += 1
        try:
            marker = deck.inspect(path)
        except (OSError, TypeError):
            marker = {}
        lifecycle = marker.get('status', 'unavailable')
        turn = marker.get('turn')
        agrees = bool(turn) and card.get('turn') == deck.key(tid + '/' + turn)
        if turn and (not agrees or status != lifecycle and not (lifecycle == 'run' and status in ('reply','quiet'))):
            different[status + '/' + lifecycle] += 1
        if title:
            matches.append(dict(snapshot=status, source=card.get('source'), lifecycle=lifecycle,
                                same_turn=agrees if turn else None, start=card.get('start'), end=card.get('end')))
    result = dict(account_sessions=len(rows), selected=sum(counts.values()), states=dict(counts),
                  history_ready=exported.get('historyReady'), snapshot_event_differences=dict(different))
    if issues:
        result['issues'] = {code: deck.connection_log.LABELS[code] for code in sorted(issues)}
    if title:
        result['matches'] = matches
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    if sys.version_info < (3,9):
        raise ValueError('请使用 Python 3.9 或更高版本。')
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='Agent Deck 用户级安装与管理')
    parser.add_argument('action', nargs='?', default='check',
                        choices=('check','install','pair','status','sessions','menu','disable','open'))
    parser.add_argument('--title', help='会话诊断时按可见会话标题的一部分筛选')
    parser.add_argument('--target', type=Path, help='固定安装目录，包含 app 子目录')
    parser.add_argument('--ip', help='指定手机所在局域网的本机 IPv4 地址')
    parser.add_argument('--account', type=int, help='首次安装有多个 Codex 账户时选择本机显示的序号')
    parser.add_argument('--monitor-only', action='store_true', help='仅读取会话状态和完成提醒')
    parser.add_argument('--no-pair', action='store_true', help='首次配对留给本机终端')
    parser.add_argument('--upgrade', action='store_true', help='在原目录升级，保留旧版目录备份')
    args = parser.parse_args()
    if args.title is not None and args.action != 'sessions':
        parser.error('--title 只用于 sessions。')
    if args.action not in ('install','check') and any((
            args.ip, args.account is not None, args.monitor_only, args.no_pair, args.upgrade)):
        parser.error('安装选项只能与 install 或 check 一起使用。')
    if args.action == 'sessions':
        session_report(args.title)
        return 0
    raw = args.target or (SOURCE if (SOURCE / MARKER).is_file() else default_directory())
    if raw.expanduser().is_symlink():
        raise ValueError('请勿选择符号链接作为安装目录。')
    dest = raw.expanduser().resolve()
    if args.action in ('install','check'):
        check_files()
        info = preflight(dest, args)
        if args.action == 'check':
            print(json.dumps(info,ensure_ascii=False,indent=2))
            return 2 if info['problems'] else 0
        if info['problems']:
            raise ValueError('\n'.join(info['problems']))
        if not sys.stdin.isatty() and (info['choose_address'] or info['choose_account']):
            raise ValueError('需要选择网卡或账户。请在本地交互式终端执行安装或明确指定参数。')
        if not info['paired'] and not args.no_pair and not sys.stdin.isatty():
            raise ValueError('请在本机终端完成配对，或先用 install --no-pair 安装。')
        deploy(dest, args.upgrade, info)
        print('程序目录', dest, flush=True)
    if not (dest/'app/portable').is_file():
        raise ValueError('未找到安装。先运行 install.py install 或用 --target 指定原目录。')
    action = args.action
    if action == 'install':
        command = ['follow.py','monitor' if info['monitor_only'] else 'enable']
        if args.no_pair:
            command.append('--no-pair')
    elif action == 'menu':
        command = ['companion.py']
    else:
        command = ['follow.py',action]
    env = dict(os.environ)
    if args.ip:
        env['CODEX_DECK_IP'] = args.ip
    if args.account is not None:
        env['CODEX_DECK_ACCOUNT'] = str(args.account)
    return subprocess.call([sys.executable,'-IB','-X','utf8',*command],cwd=dest/'app',env=env)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError,ValueError,sqlite3.Error) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
