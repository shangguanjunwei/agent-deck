"""Read only Codex hook readiness. No model call or thread is created."""
import json,os,shutil,subprocess,sys,signal
from pathlib import Path
def check():
    exe=shutil.which('codex') or str(Path.home()/'.local/bin/codex')
    path=str(Path(__file__).resolve().with_name('permission.py'))
    proc=subprocess.Popen([exe,'app-server','--stdio'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8')
    def send(**args):
        proc.stdin.write(json.dumps(args)+'\n');proc.stdin.flush()
    def get(i):
        for line in proc.stdout:
            obj=json.loads(line)
            if obj.get('id')==i:return obj
        raise RuntimeError('codex not responding')
    try:
        send(method='initialize',id=1,params={'clientInfo':{'name':'deck_status','title':'Deck','version':'0.8'},'capabilities':{'experimentalApi':True}})
        if 'result' not in get(1):return 'unknown'
        send(method='initialized')
        send(method='hooks/list',id=2,params={'cwds':[os.getcwd()]})
        obj=get(2)
        if 'result' not in obj:return 'unknown'
        for entry in obj['result']['data']:
            for hook in entry.get('hooks',[]):
                if path in hook.get('command','') and hook.get('eventName')=='permissionRequest':
                    return hook['trustStatus'] if hook.get('enabled') else 'disabled'
            if entry.get('errors'):return 'invalid'
        return 'absent'
    finally:
        proc.terminate()
        try:proc.wait(1)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
if __name__=='__main__':
    if hasattr(signal,'SIGALRM'):
        signal.signal(signal.SIGALRM,lambda *_:sys.exit(1))
        signal.alarm(9)
    print(check())
