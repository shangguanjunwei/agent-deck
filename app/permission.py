"""Codex PermissionRequest hook for a portable Deck installation."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_link import exchange
from approval_window import SOCKET_SECONDS
def main():
    data=sys.stdin.buffer.read(65537)
    if len(data)>65536:return
    h=json.loads(data)
    if h.get('agent_id') or h.get('hook_event_name')!='PermissionRequest' or h.get('tool_name') not in ('Bash','apply_patch'):return
    payload={k:h[k] for k in ('session_id','turn_id','cwd','tool_name','tool_input','hook_event_name')}
    if isinstance(h.get("tool_use_id"),str):payload["tool_use_id"]=h["tool_use_id"]
    def emit(result):
        choice=result.get('choice')
        if choice in ('allow','deny'):
            print(json.dumps({'hookSpecificOutput':{'hookEventName':'PermissionRequest','decision':{'behavior':choice}}}),flush=True)
        elif choice!='pass':raise ValueError()
    exchange(dict(payload,kind='permission'),SOCKET_SECONDS-5,emit)
if __name__=='__main__':
    try:main()
    except Exception:pass
