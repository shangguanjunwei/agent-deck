"""Use disposable local state and fake RPC messages. Never start or approve real commands."""
from pathlib import Path
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import deck
import terminal_link as tl


def cmd(n=1,**extra):
    data=dict(threadId='test',turnId='turn',itemId='item-'+str(n),kind='command',
              command='echo fixture',cwd='/fixture',availableDecisions=['accept','acceptForSession','cancel'])
    data.update(extra)
    return dict(method=tl.COMMAND,params=data,id=n)


def form(n=2):
    return dict(method=tl.INPUT,id=n,params=dict(threadId='test',turnId='turn',itemId='q-'+str(n),
        questions=[dict(id='choice',question='看到了吗？',options=[
            dict(label='有',description='两边都显示'),dict(label='没有',description='均未显示')]),
            dict(id='note',question='具体情况是什么？',options=[])]))


class Representation(unittest.TestCase):
    def test_strict_decisions(self):
        view,spec=tl.presentation(tl.COMMAND,cmd()['params'])
        self.assertTrue(view['cancelTurn'])
        self.assertIn('中断本轮',view['text'])
        self.assertEqual(tl.rpc_answer(spec,'deny'),{'decision':'cancel'})
        self.assertEqual(tl.rpc_answer(spec,'allow'),{'decision':'accept'})
        for value in ('acceptForSession','pass','accept','permanent',None):
            with self.assertRaises(ValueError):tl.rpc_answer(spec,value)
        _,decline=tl.presentation(tl.COMMAND,cmd(availableDecisions=['accept','decline','cancel'])['params'])
        self.assertEqual(tl.rpc_answer(decline,'deny'),{'decision':'decline'})

    def test_incomplete_or_extra_permissions(self):
        for changes in [dict(kind='network'),dict(environmentId='other'),dict(networkApprovalContext={}),dict(additionalPermissions={}),
                        dict(proposedNetworkPolicyAmendments=[{}]),dict(cwd='/path\nother'),
                        dict(command='a\u202eb'),dict(availableDecisions=['acceptForSession','cancel']),
                        dict(command='a'*2400),dict(command='export API_KEY=private')]:
            with self.subTest(fields=tuple(changes)):
                with self.assertRaises(ValueError):tl.presentation(tl.COMMAND,cmd(**changes)['params'])
        with self.assertRaises(ValueError):tl.presentation('unknown',{})
        patch=[dict(kind=dict(type='update',move_path='/new'),path='/old',diff='-old\n+new')]
        view,_=tl.presentation(tl.PATCH,{},patch)
        self.assertIn('/old → /new',view['text'])
        for changes in (None,[],[dict(path='file',kind=dict(type='delete'),diff='')]):
            with self.assertRaises(ValueError):tl.presentation(tl.PATCH,{},changes)
        with self.assertRaises(ValueError):tl.presentation(tl.PATCH,{'grantRoot':'/tmp'},patch)

    def test_questions_reply_with_actual_labels(self):
        data=form()['params'];view,spec=tl.presentation(tl.INPUT,data)
        self.assertEqual(view['questions'][0]['options'][0],'有 · 两边都显示')
        answers=deck.questions.answers(view['questions'],[{'index':0},{'text':'两端收到'}])
        self.assertEqual(tl.rpc_answer(spec,answers),{'answers':{'choice':{'answers':['有']},'note':{'answers':['两端收到']}}})
        for response in ([dict(choice=1)],[dict(choice=True),dict(choice=None,answer='a')]):
            with self.assertRaises(ValueError):tl.rpc_answer(spec,response)
        for change in ({'isSecret':True},{'sensitive':True},{'question':'验证码是多少？'},{'id':'note'}):
            data=form()['params'];data['questions'][0].update(change)
            with self.assertRaises(ValueError):tl.presentation(tl.INPUT,data)


@unittest.skipIf(os.name=='nt','local Unix sockets')
class OneServer(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.token='ab'*8
        self.controller=SimpleNamespace(KEYS=self.root,lock=threading.RLock(),pending={},on_desktop={},
            expired=deck.expired,desktop_view=deck.desktop_view,machine=deck.machine,phone_online=lambda:True,
            rows=lambda:[('test','local test','')],current=lambda r,t:t=='turn',valid_turn=lambda r,p:True)
        self.hub=tl.Hub(self.controller)
        self.channel=self.open()
        self.channel.windows.create()

    def open(self):
        link=tl.Channel(self.hub,self.token,self.root/'stub')
        self.hub.channels[self.token]=link
        link.threads.add('test');link.live_flags['test']={'waitingOnApproval'}
        link.ready.set()
        return link

    def test_scope_and_delayed_database(self):
        a=self.channel
        self.assertTrue(self.hub.owns('test'))
        self.assertFalse(self.hub.owns('other'))
        original=self.controller.rows
        self.controller.rows=lambda:[]
        a.incoming(cmd());a.incoming(cmd(2))
        self.assertFalse(self.controller.pending)
        self.assertEqual(len(a.staged),2)
        a.incoming(dict(method='serverRequest/resolved',params=dict(threadId='test',requestId=1)))
        self.controller.rows=original
        a.maintain()
        self.assertEqual(len(self.controller.pending),1)
        self.assertEqual(next(iter(self.controller.pending.values()))['call'],'item-2')
        a.status('test',{'type':'idle'})
        self.assertFalse(self.hub.owns('test'))
        self.assertFalse(self.controller.pending)

    def test_offline_arrival_cannot_be_reopened_by_delayed_history_or_rejoining(self):
        c=self.controller;a=self.channel
        c.phone_online=lambda:False
        original=c.rows
        c.rows=lambda:[]
        a.incoming(cmd(7))
        c.rows=original;c.phone_online=lambda:True
        with patch.object(a,'send') as send:
            a.maintain()
            send.assert_not_called()
        self.assertFalse(c.pending)
        view=next(iter(c.on_desktop.values()))['view']
        self.assertTrue(view['desktopOnly'] and view['silent'] and not view['expires'])
        a.finish_thread('test')
        a=self.open();a.incoming(dict(cmd(7),id=10))
        self.assertFalse(c.pending)
        a.incoming(cmd(11))
        r=next(iter(c.pending.values()))
        self.assertLessEqual(r['deadline'],time.time()+1800)
        self.assertGreater(r['deadline'],time.time()+1797)
        c.phone_online=lambda:False
        a.maintain()
        self.assertIs(c.pending.get(r['view']['id']),r)
        a.finish_thread('test')
        a=self.open();a.incoming(dict(cmd(11),id=15))
        self.assertAlmostEqual(r['deadline'],next(iter(c.pending.values()))['deadline'],delta=.2)

    def test_status_flag_authority_is_thread_specific(self):
        self.assertIsNone(self.hub.input_waiting('unrelated'))
        self.assertFalse(self.hub.input_waiting('test'))
        self.channel.live_flags['test']={'waitingOnUserInput'}
        self.assertTrue(self.hub.input_waiting('test'))

    def test_independent_queue_exact_retirement(self):
        a=self.channel
        a.incoming(cmd(1));a.incoming(cmd(2));a.incoming(cmd(1))
        self.assertEqual(len(self.controller.pending),2)
        first=a.requests[('test',1)]
        a.incoming(dict(method='serverRequest/resolved',params=dict(threadId='test',requestId=1)))
        self.assertEqual(len(self.controller.pending),1)
        self.assertTrue(first['retired'].is_set())
        first['answer']='allow'
        with patch.object(a,'send') as send:
            self.assertFalse(a.respond(first))
            send.assert_not_called()
        second=a.requests[('test',2)]
        self.assertFalse(second['retired'].is_set())
        a.incoming(dict(method='turn/completed',params=dict(threadId='test',turn={'id':'old'})))
        self.assertTrue(self.controller.pending)
        a.incoming(dict(method='turn/completed',params=dict(threadId='test',turn={'id':'turn'})))
        self.assertFalse(self.controller.pending)

    def test_approval_or_question_remains_computer_only(self):
        a=self.channel
        a.incoming(cmd());a.incoming(form())
        with patch.object(a,'send') as send:
            r=a.requests[('test',1)]
            r['answer']='pass';r['event'].set()
            self.assertTrue(a.respond(r))
            q=a.requests[('test',2)];q['until']=time.monotonic()-1
            a.maintain()
            send.assert_not_called()
        self.assertFalse(self.controller.pending)
        self.assertEqual(len(self.controller.on_desktop),2)
        self.assertTrue(self.controller.on_desktop[q['view']['id']]['view']['nativeQuestion'])
        self.assertNotIn('questions',self.controller.on_desktop[q['view']['id']]['view'])
        a.finish_thread('test')
        # A fresh service and fresh RPC ids may refer to the exact same items.
        a=self.open()
        a.incoming(dict(cmd(),id=11));a.incoming(dict(form(),id=12))
        self.assertEqual(len(self.controller.on_desktop),2)
        self.assertFalse(self.controller.pending)
        a.incoming(cmd(9))
        self.assertEqual(len(self.controller.pending),1)
        for key in list(a.requests):a.finish(key,True)
        self.assertEqual(a.windows.read(),{})

    def test_deadline_survives_reconnect_and_clock_changes(self):
        a=self.channel
        w=a.windows
        k=w.identify(form())
        with patch('terminal_link.time.time',return_value=10000),patch('terminal_link.time.monotonic',return_value=200):
            self.assertEqual(w.limits(k,11800),(11800,2000))
        with patch('terminal_link.time.time',return_value=9750),patch('terminal_link.time.monotonic',return_value=950):
            self.assertEqual(self.open().windows.limits(k,11550),(10800,2000))
        raw=w.path.read_text()
        self.assertNotIn('test',raw)
        self.assertNotIn('choice',raw)
        self.assertNotIn('turn',raw)
        self.assertEqual(w.path.stat().st_mode&0o077,0)
        self.assertEqual(len(next(iter(json.loads(raw)))),64)
        with patch('terminal_link.time.time',return_value=11801),patch('terminal_link.time.monotonic',return_value=1800):
            self.assertEqual(w.limits(k,13601),(0,0))

    def test_private_prompts_do_not_leak(self):
        a=self.channel
        p=form()
        p['params']['questions'][0].update(isSecret=True,question='do not replicate')
        a.incoming(p);a.incoming(cmd(additionalPermissions={'private':'do not replicate'}))
        self.assertFalse(self.controller.pending)
        views=[row['view'] for row in self.controller.on_desktop.values()]
        self.assertEqual(len(views),2)
        self.assertNotIn('do not replicate',json.dumps(views))
        self.assertTrue(all(v['desktopOnly'] and v['expires']==0 for v in views))
        a.windows.path.write_text('bad')
        a.incoming(cmd(5))
        self.assertFalse(self.controller.pending)

    def test_stale_turn_and_retry_are_rejected(self):
        a=self.channel
        a.incoming(cmd())
        r=a.requests[('test',1)]
        r['answer']='allow'
        self.controller.valid_turn=lambda *_:False
        with patch.object(a,'send') as send:
            self.assertFalse(a.respond(r))
            send.assert_not_called()
        self.assertFalse(self.controller.pending)
        self.assertTrue(r['retired'].is_set())

    def test_external_challenge_and_permission_stay_in_terminal(self):
        a=self.channel
        a.incoming(dict(id=3,method=tl.ELICITATION,params=dict(threadId='test',turnId='turn',
                        mode='openai/userVerification',challenge='never on phone')))
        a.incoming(dict(id=4,method=tl.PERMISSIONS,params=dict(threadId='test',turnId='turn',
                        itemId='privilege',reason='never on phone',permissions={'network':True})))
        self.assertEqual(len(self.controller.on_desktop),2)
        self.assertNotIn('never on phone',str(self.controller.on_desktop))
        self.assertFalse(self.controller.pending)
        a.incoming(dict(method='serverRequest/resolved',params=dict(threadId='test',requestId=4)))
        self.assertEqual(len(self.controller.on_desktop),1)
        a.incoming(dict(method='serverRequest/resolved',params=dict(threadId='test',requestId=3)))
        self.assertFalse(self.controller.on_desktop)

    def test_socket_path_is_scoped(self):
        for value in ('file:///tmp/test','../another','a'*15,None):
            with self.assertRaises(ValueError):tl.endpoint(self.root,value)
        endpoint=tl.endpoint(self.root,self.token)
        endpoint.symlink_to('/tmp/elsewhere.sock')
        with self.assertRaises(OSError):tl.endpoint(self.root,self.token,True)
        self.assertFalse(self.hub.access({'action':'allow'}).get('attached'))


if __name__=='__main__':unittest.main()
