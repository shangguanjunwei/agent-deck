"""Structured question and reply validation. No generic 'send to chat' action."""
import hashlib,json,re

HIDDEN=re.compile(r'[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]')
def valid_text(s,maxlen):
    return isinstance(s,str) and 0<len(s)<=maxlen and bool(s.strip()) and not HIDDEN.search(s) and len(s.encode('utf-8'))<=maxlen*4

def normalize(values):
    if not isinstance(values,list) or not 1<=len(values)<=8:raise ValueError('一次可询问 1 至 8 题')
    out=[]
    for q in values:
        if not isinstance(q,dict) or not valid_text(q.get('title'),1600):raise ValueError('题目缺失、过长或包含不可见字符')
        choices=q.get('options')
        if choices is None:choices=[]
        if not isinstance(choices,list) or len(choices)>10 or any(not valid_text(s,320) for s in choices):
            raise ValueError('每题最多 10 项，每项 320 字')
        if len(set(s.strip() for s in choices))!=len(choices):raise ValueError('不能有相同选项')
        out.append(dict(title=q['title'],options=choices))
    return out

def answers(questions,values):
    if not isinstance(values,list) or len(values)!=len(questions):raise ValueError('请答完所有问题')
    out=[]
    for q,a in zip(questions,values):
        if not isinstance(a,dict):raise ValueError('回答无效')
        if set(a)=={'index'} and type(a['index']) is int and 0<=a['index']<len(q['options']):
            out.append(dict(answer=q['options'][a['index']],choice=a['index']+1))
        elif set(a)=={'text'} and valid_text(a['text'],1024):
            out.append(dict(answer=a['text'],choice=None))
        else:raise ValueError('回答超出范围或含有不可见字符')
    return out

SENSITIVE=re.compile(r'密码|口令|验证码|私钥|密钥|访问令牌|恢复码|助记词|(?:password|one.time code|secret|api[ _-]?key|token|private key|passphrase|otp)\b',re.I)

def notice_id(tid,turn,ident,index):
    seed=json.dumps([tid,turn,ident,index],ensure_ascii=True).encode('ascii')
    return hashlib.sha256(seed).hexdigest()[:32]

def notice(tid,turn,ident,index,q):
    # A native Codex prompt remains owned by its originating client. This is
    # display-only. Never copy adjacent messages, returned answers or identifiers.
    text='电脑上有一条待回复的问题，请打开原会话查看。'
    if isinstance(q,dict) and not (q.get('isSecret') or q.get('is_secret') or q.get('sensitive')):
        title=q.get('title') or q.get('question')
        options=q.get('options') or []
        if valid_text(title,1600) and isinstance(options,list) and len(options)<=10:
            values=[v.get('label') if isinstance(v,dict) else v for v in options]
            if all(valid_text(v,320) for v in values):
                summary='\n'.join([title]+['%d. %s'%(i,v) for i,v in enumerate(values,1)])
                if len(summary)<=2400 and not SENSITIVE.search(summary):text=summary
    return dict(id=notice_id(tid,turn,ident,index),desktopOnly=True,nativeQuestion=True,
                expires=0,kind='电脑提问',text=text)

def open_items(con,tid,turn,include_text=False,*,separate=False):
    # Walk newest to oldest. A partial answer only resolves its own item/index.
    answered=set();pending=[];closed=set();advice=[];later_chat=False
    for kind,ident,body in con.execute("""select item_type,item_id,item_json from thread_items
       where thread_id=? and turn_id=? and ((item_type='agentMessage' and instr(item_json,'"questions"') and
       case when json_valid(item_json) then json_array_length(item_json,'$.questions')>0 else 0 end)
       or item_type in ('userMessage','requestUserInput','toolRequestUserInput'))
       order by rollout_ordinal desc""",(tid,turn)):
        try:
            item=json.loads(body)
            if kind=='userMessage':
                for block in item.get('content',[]):
                    if block.get('type')!='text':continue
                    match=re.fullmatch(r'\s*<send_user_message_question_reply>\s*(\[.*\])\s*</send_user_message_question_reply>\s*',block.get('text',''),re.S)
                    if not match:
                        # Ordinary chat only supersedes an informational reminder.
                        # It never counts as an answer to an outstanding live request.
                        if str(block.get('text','')).strip():later_chat=True
                        continue
                    for entry in json.loads(match[1]):
                        key=json.loads(entry['questionItemId'])
                        if (isinstance(key,list) and len(key)==3 and key[0]=='request_user_input_async'
                                and isinstance(key[1],str) and type(key[2]) is int
                                and isinstance(entry.get('answer'),str)):
                            answered.add((key[1],key[2]))
                continue
            if ident in closed:continue
            closed.add(ident)
            if kind=='agentMessage' and item.get('delivery')!='async':continue
            passive=separate and kind=='agentMessage'
            if passive and (later_chat or not include_text or len(advice)>=12):continue
            if item.get('answers') or item.get('status') in ('completed','failed','cancelled','canceled','interrupted','declined'):
                continue
            qs=item.get('questions') or [None]
            if not isinstance(qs,list):qs=[None]
            for i in reversed(range(len(qs))):
                if (ident,i) in answered:continue
                if not include_text:return ([True],[]) if separate else [True]
                q=None if item.get('isSecret') or item.get('is_secret') or item.get('sensitive') else qs[i]
                if passive:
                    # Async desktop messages can coexist with an executing turn.
                    # Keep them out of the blocking approval / input queue.
                    if len(advice)<12:advice.append(dict(notice(tid,turn,ident,i,q),advisory=True))
                    continue
                pending.append(notice(tid,turn,ident,i,q))
                if separate and len(pending)>=12:return pending[::-1],advice[::-1]
                if len(pending)>=12:return pending[::-1]
        except (ValueError,TypeError,KeyError,AttributeError):continue
    return (pending[::-1],advice[::-1]) if separate else pending[::-1]

def outstanding(con,tid,turn):
    return bool(open_items(con,tid,turn))
