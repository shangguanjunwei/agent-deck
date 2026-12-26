"""One approval budget across the foreground client, relay and Codex watchdog."""
import json, os, tempfile
from pathlib import Path

PHONE_SECONDS = 30 * 60
SOCKET_SECONDS = PHONE_SECONDS + 8
HOOK_SECONDS = PHONE_SECONDS + 15
OLD_HOOK_SECONDS = 105

def config(command, seconds=HOOK_SECONDS):
    action = dict(type='command', command=command, timeout=seconds)
    data = {'hooks': {'PermissionRequest': [
        dict(matcher='^(Bash|apply_patch)$', hooks=[action])
    ]}}
    return json.dumps(data, indent=2, ensure_ascii=False)+'\n'

def upgrade(path, command):
    """Migrate only our own exact previous config. No trust settings are touched."""
    if path.is_symlink() or not path.is_file():
        raise ValueError('未找到本工具原有的普通配置文件。')
    original = path.read_bytes()
    if original.decode('utf-8').replace('\r\n','\n') != config(command, OLD_HOOK_SECONDS):
        raise ValueError('这不是本工具的原始配置，已保留原文件。')
    data = original.replace(b'"timeout": 105',b'"timeout": '+str(HOOK_SECONDS).encode('ascii'))
    if data.decode('utf-8').replace('\r\n','\n') != config(command):
        raise ValueError('审批等待时间未能核对，已保留原文件。')
    fd, name = tempfile.mkstemp(prefix='.deck-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if path.is_symlink() or path.read_bytes()!=original:
            raise ValueError('配置刚刚更改，请重新核对。')
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)

def setup(path, command):
    body=config(command)
    print('配置路径',path)
    if path.is_symlink():
        print('目标是链接，已保留原状。');return
    if path.exists():
        existing=path.read_text(encoding='utf-8')
        if existing not in (body,config(command,OLD_HOOK_SECONDS)):
            print('已有其他配置，已保留原文件。若要手动合并，请先核对下列内容。')
            print(body);return
        old=existing!=body
        if old:print('输入 UPDATE 将手机审批等待时间改为 30 分钟，之后需在 Codex 中重新信任。')
        opt=input('输入 REMOVE 仅移除本工具的配置，回车取消  ').strip()
        if old and opt=='UPDATE':
            upgrade(path,command)
            print('已改为 30 分钟。请在本机 Codex 的 Hooks 设置或 /hooks 中核对并信任，再打开新会话。')
        elif opt=='REMOVE' and not path.is_symlink() and path.read_text(encoding='utf-8')==existing:
            path.unlink();print('已移除。请重新打开相关 Codex 会话。')
        return
    print('将本机 Codex 的受支持命令与文件补丁审批交给已配对的手机。')
    print('手机收到审批后可处理 30 分钟，超时交回电脑。外层另有 15 秒用于收尾。')
    print(body)
    if input('输入 INSTALL 添加，回车取消  ').strip()=='INSTALL':
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with path.open('x',encoding='utf-8') as f:f.write(body)
        print('请在本机 Codex 的 Hooks 设置或 /hooks 中核对并信任此命令，再新建会话。')
