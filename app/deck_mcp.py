"""Tool-free, optional Codex stdio integration with one local status resource."""
from pathlib import Path
import json
import os
import sys
import threading
sys.path.insert(0,str(Path(__file__).resolve().parent))

URI='codex-deck://local/status'


def activate():
    try:
        if os.environ.get('CODEX_DECK_INTERNAL'):return
        import link_state
        if not link_state.linked():return
        host=link_state.proc.from_client()
        if host:link_state.attach(host)
    except Exception:
        # An unpaired phone or an unavailable LAN must never block Codex.
        pass


def message(r):
    method=r.get('method')
    if method=='initialize':
        return dict(protocolVersion=(r.get('params') or {}).get('protocolVersion','2025-06-18'),
                    capabilities={'resources':{},'tools':{}},
                    serverInfo={'name':'codex-deck-link','version':'0.13.2'})
    if method=='ping':return {}
    if method=='tools/list':return {'tools':[]}
    if method=='resources/list':
        return {'resources':[dict(uri=URI,name='Agent Deck 本机连接状态',mimeType='application/json')]}
    if method=='resources/templates/list':return {'resourceTemplates':[]}
    if method=='resources/read' and (r.get('params') or {}).get('uri')==URI:
        try:
            import link_state
            status=link_state.summary()
        except Exception:status={'ready':False}
        return dict(contents=[dict(uri=URI,mimeType='application/json',text=json.dumps(status))])
    return None


def main():
    started=False
    for line in sys.stdin.buffer:
        try:
            req=json.loads(line)
            if not isinstance(req,dict) or req.get('jsonrpc')!='2.0':continue
            if 'id' not in req:continue
            result=message(req)
            reply={'jsonrpc':'2.0','id':req['id']}
            if result is None:reply['error']={'code':-32601,'message':'Method not found'}
            else:reply['result']=result
            if req.get('method')=='initialize' and not started:
                started=True
                startup=threading.Thread(target=activate,daemon=True)
                startup.start()
                startup.join(timeout=.35)
            sys.stdout.buffer.write(json.dumps(reply,ensure_ascii=False).encode('utf-8')+b'\n')
            sys.stdout.buffer.flush()
        except (ValueError,TypeError,AttributeError):continue
        except (BrokenPipeError,OSError):break

if __name__=='__main__':main()
