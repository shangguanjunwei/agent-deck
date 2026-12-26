#!/usr/bin/env python3
"""Receive an answer from the paired phone or observe a native Codex reply and return the user's answer to this running Codex command."""
import argparse, json, os, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from local_link import exchange

def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='在当前 Codex 会话中等候手机或电脑回答。只用于偏好问答，不可替代权限审批。')
    parser.add_argument('question',nargs='?',help='问题正文')
    parser.add_argument('-o','--option',action='append',default=[],help='选项，可多次传入。不传即为文字回复。')
    parser.add_argument('--json',action='store_true',help='从标准输入读取 [{"title":"问题","options":["选项"]}]')
    parser.add_argument('--timeout',type=int,default=300,help='等待秒数，范围 30–900')
    parser.add_argument('--check',action='store_true',help='只检查当前会话与问答通道是否可用')
    parser.add_argument('--follow',action='store_true',help='仅跟随当前会话接下来发出的一道同标题 Codex 原生普通问题')
    args=parser.parse_args()
    if args.follow and (args.check or args.json or args.option or not args.question):
        raise ValueError('--follow 只需提供下一道原生题目的标题，不另传选项')
    thread=os.environ.get('CODEX_THREAD_ID') or os.environ.get('CODEX_SESSION_ID')
    if not thread:raise ValueError('请从正在运行的 Codex 会话执行此命令')
    if not 30<=args.timeout<=900:raise ValueError('等待时间应为 30 至 900 秒')
    if args.json and (args.question or args.option):raise ValueError('请只选一种输入方式')
    if not args.check and not args.json and not args.question:raise ValueError('请给出具体问题')
    questions=json.loads(sys.stdin.buffer.read(58000)) if args.json else [{'title':args.question,'options':args.option}]
    payload=dict(kind='check' if args.check else 'question',session_id=thread,questions=questions,timeout=args.timeout)
    if args.follow:
        payload.pop('questions')
        payload.update(follow=True,title=args.question)
    def accept(result):
        if args.check:
            if result.get('ready') is not True:raise ValueError('问答通道暂时不可用')
        else:
            if args.follow and result=={'source':'codex-desktop','handled':True}:
                print(json.dumps(result,ensure_ascii=False),flush=True)
                return
            if result.get('source')!='paired-phone':raise ValueError('无法核实回答来源')
            answers=result.get('answers')
            if not isinstance(answers,list) or len(answers)!=len(questions):raise ValueError('回答数量不符')
            for answer,q in zip(answers,questions):
                text=answer.get('answer');option=answer.get('choice')
                if not isinstance(text,str) or not text.strip():raise ValueError('回答无效')
                if args.follow and option is not None:
                    if type(option)!=int or not 1<=option<=10:raise ValueError('选项编号无效')
                elif option is not None and (type(option)!=int or not 1<=option<=len(q['options']) or text!=q['options'][option-1]):
                    raise ValueError('选项与原问题不符')
        print(json.dumps(result,ensure_ascii=False),flush=True)
    def listening():print(json.dumps({'listening':True}),file=sys.stderr,flush=True)
    exchange(payload,args.timeout,accept,listening if args.follow else None)

if __name__=='__main__':
    try:main()
    except (ValueError,TypeError,KeyError) as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False),flush=True);sys.exit(2)
    except (OSError,EOFError):
        print(json.dumps({'error':'未收到有效回答。请检查连接并在原会话继续。'},ensure_ascii=False),flush=True);sys.exit(3)
