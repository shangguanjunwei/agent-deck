"""Private local transport between the Codex process and this user's Deck service."""
import json, os, socket, stat
from pathlib import Path

BASE=Path(__file__).resolve().parent
def storage():
    if 'CODEX_DECK_DIR' in os.environ:
        return Path(os.environ['CODEX_DECK_DIR']).expanduser().resolve()
    pin=BASE/'service-dir'
    if pin.is_file():
        return Path(pin.read_text(encoding='utf-8').strip()).resolve()
    package=BASE.parents[1]
    if (package/'deck.py').is_file() and not (package/'portable').exists():
        return package.parents[1]/'work/keys'
    return Path.home()/'.codex-deck'

def exchange(payload,timeout,accept,on_listening=None):
    path=storage()/'relay.json'
    if os.name!='nt':
        for p in (path.parent,path):
            st=p.lstat()
            if st.st_uid!=os.getuid() or st.st_mode & 0o077 or stat.S_ISLNK(st.st_mode):
                raise OSError('请核对本机连接文件权限')
    cfg=json.loads(path.read_text(encoding='utf-8'))
    packet=json.dumps(dict(payload,ticket=cfg['ticket']),ensure_ascii=False).encode('utf-8')
    if len(packet)>60000:raise ValueError('问题过长')
    with socket.create_connection(('127.0.0.1',int(cfg['port'])),timeout=2) as client:
        client.sendall(packet+b'\n')
        client.settimeout(timeout+5)
        with client.makefile('rb') as channel:
            data=channel.readline(64000)
            if not data:raise OSError('电脑没有收到有效回答')
            result=json.loads(data)
            if on_listening and result=={'listening':True}:
                on_listening()
                data=channel.readline(64000)
                if not data:raise OSError('问答连接已结束')
                result=json.loads(data)
            if result.get('error'):raise ValueError(result['error'])
            accept(result)
            client.sendall(b'accepted')
