"""Read-only tracking for a permission request returned to Codex."""
import json, re, shlex, sqlite3
from pathlib import Path

# PermissionRequest often has no tool_use_id. Bind only an unambiguous open
# call in this specific turn. A title or a new message cannot resolve it.
MARKERS=(b'"turn_context"',b'"task_started"',b'"function_call"',b'"custom_tool_call"',
         b'"function_call_output"',b'"custom_tool_call_output"')
def _same(command, candidate):
    if isinstance(candidate,list):
        return all(isinstance(x,str) for x in candidate) and command in (shlex.join(candidate),' '.join(candidate))
    if not isinstance(candidate,str):return False
    if command==candidate:return True
    try:
        args=shlex.split(command)
        return (len(args)==3 and Path(args[0]).name in ('sh','bash','zsh','dash','fish')
                and args[1] in ('-lc','-c') and args[2]==candidate)
    except ValueError:return False

def _matches(item,tool,cmd):
    name=item.get('name')
    if tool=='apply_patch':
        if name!='apply_patch':return False
        if item.get('input')==cmd:return True
    elif name not in ('exec_command','shell_command','shell','Bash'):return False
    try:
        args=item.get('arguments') or '{}'
        if isinstance(args,str):args=json.loads(args)
        if not isinstance(args,dict):return False
        return _same(cmd,args.get('cmd',args.get('command',args.get('patch'))))
    except (ValueError,TypeError):return False

def identify(home, path, turn, payload):
    direct=payload.get('tool_use_id')
    if isinstance(direct,str) and re.fullmatch(r'[\w:.-]{1,256}',direct):return direct
    try:
        p=Path(path).resolve()
        if home/'sessions' not in p.parents or not p.is_file():return ''
        with p.open('rb') as f:
            f.seek(0,2)
            start=max(0,f.tell()-4*1024*1024)
            f.seek(start)
            if start:f.readline(4*1024*1024)
            lines=f.read(4*1024*1024).splitlines()
        open_calls=set();closed=set()
        for line in reversed(lines):
            if not any(m in line for m in MARKERS):continue
            try:
                obj=json.loads(line)
                event=obj.get('type');item=obj['payload'];ty=item.get('type')
                if event=='turn_context' or (event=='event_msg' and ty=='task_started'):
                    if item.get('turn_id'):
                        return next(iter(open_calls)) if item['turn_id']==turn and len(open_calls)==1 else ''
                if event!='response_item':continue
                ident=item.get('call_id')
                if not isinstance(ident,str) or not 1<=len(ident)<=256:continue
                if ty in ('function_call_output','custom_tool_call_output'):closed.add(ident)
                elif ty in ('function_call','custom_tool_call') and ident not in closed and _matches(
                        item,payload['tool_name'],payload['tool_input']['command']):
                    open_calls.add(ident)
            except (AttributeError,ValueError,TypeError,KeyError):continue
    except (OSError,ValueError,TypeError,RuntimeError):pass
    return ''

def resolved(con, r):
    if not con or not r.get('call'):return False
    try:
        row=con.execute("""select json_extract(item_json,'$.status'),json_extract(item_json,'$.processId')
            from thread_items where thread_id=? and turn_id=? and item_id=?
            and item_type in ('commandExecution','fileChange') order by rollout_ordinal desc limit 1""",
            (r['thread'],r['turn'],r['call'])).fetchone()
        return bool(row and (row[0] in ('completed','declined','failed','cancelled','canceled','interrupted')
                    or (row[0]=='inProgress' and row[1] is not None)))
    except sqlite3.Error:return False
