"""Return one phone request to the original Codex approval prompt on this PC."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_link import exchange

def send(action,ident=None):
    result={}
    exchange(dict(kind='desktop',action=action,id=ident),4,result.update)
    return result

def main():
    print('电脑接管审批  ·  Agent Deck\n')
    print('在这台电脑选中请求后，回原 Codex 会话审批。接管本身不会允许或拒绝。')
    while True:
        try:
            requests=send('list')['requests']
            if not requests:
                print('\n没有等待手机操作的审批。已交回电脑的请求请在 Codex 查看。')
                return
            print('\n当前的手机审批')
            for i,r in enumerate(requests,1):
                seconds=r['seconds']
                print('  %2d    %02d:%02d    %s    %s'%(i,seconds//60,seconds%60,r['kind'],r['name']))
            answer=input('\n输入要接管的编号，回车刷新，Q 退出  ').strip()
            if answer.lower()=='q':return
            if not answer.isdecimal() or len(answer)>3 or not 1<=int(answer)<=len(requests):continue
            ident=requests[int(answer)-1]['id']
            r=send('detail',ident)
            print('\n'+r['name']+'\n'+'─'*36+'\n'+r['text']+'\n'+'─'*36)
            if input('输入 Y 交回本机 Codex，直接回车保留手机审批  ').strip().lower()!='y':continue
            if send('take',ident).get('ok'):
                print('\n已通知手机停止审批这条请求。请回本机原 Codex 会话决定是否允许。')
                return
        except ValueError as error:print(str(error))

if __name__=='__main__':
    try:main()
    except (EOFError,KeyboardInterrupt):pass
    except (OSError,KeyError):print('请先打开本机电脑端服务，选择问答与审批模式。')
