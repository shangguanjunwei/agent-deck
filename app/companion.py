#!/usr/bin/env python3
"""Interactive console for an additional, separately paired computer."""
import os,shlex,shutil,subprocess,sys
from pathlib import Path
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
import machine,install_skill,approval_window,follow,link_state
from local_link import storage
ROOT=storage()

def configure():
    dest=Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).expanduser()/'hooks.json'
    exe=str(Path(sys.executable).resolve())
    hook=str(BASE/'permission.py')
    if os.name=='nt':
        if any(c in hook for c in '%!^&|<>\r\n"$' + chr(96)):
            print('请把服务放在不带特殊符号的路径中，建议使用自己的用户目录。');return
        # Codex can launch a Windows hook through the user's shell.
        cmd=('py -3' if shutil.which('py') else 'python')+' -IB "'+hook+'"'
    else:cmd=shlex.join([exe,'-IB',hook])
    approval_window.setup(dest,cmd)

def main():
    if not (BASE/'portable').is_file():
        raise SystemExit('本机请使用「连接手机.command」。其他电脑请先解压跨平台电脑端包。')
    if sys.version_info<(3,9):raise SystemExit('请使用 Python 3.9 或更高版本。')
    os.umask(0o077)
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.name!='nt':
        s=ROOT.lstat()
        if ROOT.is_symlink() or s.st_uid!=os.getuid() or s.st_mode&0o077:
            raise SystemExit('请把本机 .codex-deck 配对目录设为仅当前用户可访问。')
    if '--check' in sys.argv:
        import deck
        print('运行环境',machine.OS,'Python',sys.version.split()[0])
        print('本地 Codex 数据库', '已找到' if deck.DB.is_file() else '未找到')
        print('局域网地址数量',len(machine.addresses()));return
    print('Agent Deck 0.13.1    '+machine.OS+'    '+machine.host_name())
    follow.status()
    dest=Path(os.environ.get('CODEX_HOME',Path.home()/'.codex')).expanduser()/'hooks.json'
    if dest.is_file() and not dest.is_symlink():
        try:
            import json
            groups=json.loads(dest.read_text(encoding='utf-8'))['hooks'].get('PermissionRequest',[])
            if any(str(BASE/'permission.py') in action.get('command','') and
                   action.get('timeout',0)<approval_window.HOOK_SECONDS
                   for group in groups for action in group.get('hooks',[])):
                print('此电脑仍使用旧审批时限。要等满 30 分钟，请选 4 核对配置，再按提示更新并在 Codex 中信任。')
        except (OSError,ValueError,TypeError,AttributeError,KeyError):pass
    while True:
        print('\n  1  跟随 Codex · 仅状态和完成提醒\n  2  跟随 Codex · 监控、提醒和手机问答（默认）\n  3  安装可选手机提问技能\n  4  配置或移除可选审批钩子\n  5  修改电脑名称\n  6  撤销本机的手机配对\n  7  从手机接管原桌面审批\n  8  查看连接日志\n  9  取消跟随 Codex 并停止服务\n  P  重新生成配对码\n  Q  退出设置\n')
        print('选 1 或 2 只在当前用户的 Codex 配置中登记本机连接组件。不会添加系统登录项。')
        print('首次配置后可关闭此窗口。普通桌面审批沿用原有的钩子设置。')
        command=input('输入编号，回车选 2  ').strip().lower() or '2'
        if command=='q':return
        if command=='3':
            install_skill.install();continue
        if command=='4':
            configure();continue
        if command=='5':
            name=machine.clean_name(input('新名称，回车不修改  '))[:24]
            if name:machine.write_private(ROOT/'name',name);print('已保存',name)
            continue
        if command=='6':
            print('撤销配对会同时停止此电脑的服务。')
            if input('输入 REVOKE 让旧手机配对在下次启动时失效  ').strip()=='REVOKE':
                link_state.request_stop()
                (ROOT/'paired').unlink(missing_ok=True);print('已撤销本机保存的配对。')
            continue
        if command=='8':
            import connection_log
            connection_log.report(include_system=True);continue
        if command=='7':
            import desktop
            desktop.main();continue
        if command=='9':follow.off();return
        if command=='p':follow.pair();return
        if command in ('1','2'):follow.setup(command=='2');return

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
    except ValueError as exc:sys.exit(str(exc))
    except (OSError,subprocess.SubprocessError) as exc:
        print('启动未完成，请检查本机 Python、证书工具和局域网地址。')
        raise SystemExit(str(exc))
