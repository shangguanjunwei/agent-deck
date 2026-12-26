"""Bind one ordinary, explicitly followed Codex async question. Read-only history access."""
import json
import re

import questions

_REPLY = re.compile(r'\s*<send_user_message_question_reply>\s*(\[.*\])\s*</send_user_message_question_reply>\s*', re.S)


def position(db, thread, turn):
    row = db.execute('select max(rollout_ordinal) from thread_items where thread_id=? and turn_id=?',
                     (thread, turn)).fetchone()
    return row[0] if row and row[0] is not None else -1


def lookup(db, thread, turn, after, title):
    """Watch only a new, non-secret, single question bearing the exact expected title."""
    if not questions.valid_text(title, 1600) or questions.SENSITIVE.search(title):
        raise ValueError('仅可跟随非敏感的普通问题')
    candidates = []
    for ordinal, ident, raw in db.execute("""select rollout_ordinal,item_id,item_json from thread_items
       where thread_id=? and turn_id=? and rollout_ordinal>? and item_type='agentMessage'
       and instr(item_json,'"questions"') order by rollout_ordinal asc""", (thread, turn, after)):
        item = json.loads(raw)
        qs = item.get('questions')
        if (item.get('delivery') != 'async' or not isinstance(qs, list) or len(qs) != 1
                or not isinstance(qs[0], dict) or qs[0].get('title') != title):
            continue
        if (not isinstance(ident, str) or not ident or
                any(part.get(flag) for part in (item, qs[0]) for flag in ('isSecret', 'is_secret', 'sensitive'))):
            raise ValueError('这道题只能在原会话回答')
        if item.get('status') in ('completed', 'failed', 'interrupted', 'cancelled', 'canceled'):
            raise ValueError('原问题已结束')
        schema = questions.normalize(qs)
        if any(questions.SENSITIVE.search(choice) for choice in schema[0]['options']):
            raise ValueError('请在原会话确认敏感信息')
        candidates.append(dict(ordinal=ordinal, ident=ident, schema=schema,
                               id=questions.notice_id(thread, turn, ident, 0)))
    if len(candidates) > 1:
        raise ValueError('同一轮有多道同名问题，请在原会话作答')
    return candidates[0] if candidates else None


def answered(db, thread, turn, origin):
    """Check only the exact reply marker. Desktop text is delivered by Codex itself."""
    for (raw,) in db.execute("""select item_json from thread_items where thread_id=? and turn_id=?
       and rollout_ordinal>? and item_type='userMessage' and instr(item_json,'<send_user_message_question_reply>')
       order by rollout_ordinal desc""", (thread, turn, origin['ordinal'])):
        try:
            for block in json.loads(raw).get('content', []):
                if block.get('type') != 'text':
                    continue
                match = _REPLY.fullmatch(block.get('text', ''))
                if not match:
                    continue
                for reply in json.loads(match.group(1)):
                    key = json.loads(reply.get('questionItemId', ''))
                    if (key == ['request_user_input_async', origin['ident'], 0]
                            and type(key[-1]) is int and isinstance(reply.get('answer'), str)):
                        return True
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return False
