"""Exercise the normal snapshot code against isolated, synthetic Codex turn records."""
import json, os, sqlite3, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import deck

class SessionStatus(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.now=int(time.time())
        self.path=root/'sessions'/'fixture.jsonl'
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({'type':'event_msg','payload':{
            'type':'task_started','turn_id':'run-1','started_at':self.now-90000}})+'\n')
        self.db=root/'turns.sqlite'
        with sqlite3.connect(self.db) as db:
            db.executescript("""
            create table thread_turns (thread_id text,turn_id text,rollout_ordinal int,status text,
                started_at int,completed_at int);
            create table thread_items (thread_id text,turn_id text,rollout_ordinal int,item_type text,
                item_id text,item_json text);
            """)
            db.execute('insert into thread_turns values (?,?,?,?,?,?)',
                       ('session','run-1',1,'inProgress',self.now-90000,None))
            # A completed tool is not the end of a turn.
            db.execute('insert into thread_items values (?,?,?,?,?,?)',
                       ('session','run-1',1,'mcpToolCall','tool','{"status":"completed"}'))
        overrides=patch.multiple(deck,HOME=root,HISTORY=self.db,cache={},pending={},on_desktop={})
        overrides.start()
        self.addCleanup(overrides.stop)
    def snapshot(self,age,**kwargs):
        updated=self.now-age
        os.utime(self.path,(updated,updated))
        row=('session','test','','%s'%self.path,updated,'/tmp','on-request')
        with patch.object(deck,'rows',return_value=[row]),patch.object(deck.time,'time',return_value=self.now):
            return deck.snapshot(**kwargs)

    def test_only_real_input_blocks_running_turn(self):
        with sqlite3.connect(self.db) as db:
            db.execute("insert into thread_items values ('session','run-1',2,'agentMessage','note',?)",
                (json.dumps(dict(delivery='async',questions=[dict(title='any news?',options=['a','b'])])),))
            db.execute("insert into thread_items values ('session','run-1',3,'commandExecution','cmd','{}')")
        def card(v=18):
            return self.snapshot(900,native=True,client_version=v)['items'][0]
        self.assertEqual(card()['status'],'run')
        self.assertFalse(card()['request'])
        self.assertTrue(card()['hints'][0]['advisory'])
        self.assertNotIn('hints',card(16))
        with sqlite3.connect(self.db) as db:
            db.execute("insert into thread_items values('session','run-1',4,'userMessage','text',?)",
                (json.dumps(dict(content=[dict(type='text',text='ordinary chat')])),))
        self.assertNotIn('hints',card())
        with sqlite3.connect(self.db) as db:
            db.execute("insert into thread_items values('session','run-1',5,'toolRequestUserInput','open','{}')")
            db.execute("insert into thread_items values('session','run-1',6,'userMessage','msg',?)",
                (json.dumps(dict(content=[dict(type='text',text='unrelated')])),))
            db.execute("insert into thread_items values('session','run-1',7,'commandExecution','cmd2','{}')")
        self.assertEqual(card()['status'],'reply')
        self.assertTrue(card()['request']['desktopOnly'])
        with patch.object(deck.terminals,'input_waiting',return_value=False):
            self.assertEqual(card()['status'],'run')
            self.assertIsNone(card()['request'])
        with sqlite3.connect(self.db) as db:
            db.execute("insert into thread_items values('session','run-1',8,'toolRequestUserInput','open',?)",
                       (json.dumps({'status':'completed'}),))
        self.assertEqual(card()['status'],'run')

    def test_completions_while_offline_are_paginated_by_host_time_and_opaque_turn(self):
        then=self.now-86400
        with sqlite3.connect(self.db) as db:
            for i in range(303):
                t=then+(i//280)*2
                db.execute("insert into thread_turns values (?,?,?,'completed',?,?)",
                           ('session','task'+str(i),i+2,t-1,t))
            db.execute("insert into thread_turns values ('session','live',500,'inProgress',?,null)",(self.now-60,))
            db.execute("insert into thread_turns values ('other','private',900,'completed',?,?)",(then-5,then))
        self.assertFalse(self.snapshot(0,native=True,client_version=16)['completed'])
        self.assertFalse(self.snapshot(0,native=True,client_version=18)['completed'])
        cursor=[then,''];done=[];size=[]
        while cursor:
            x=self.snapshot(0,native=True,client_version=18,history_after=cursor)
            self.assertTrue(x['historyReady'])
            self.assertEqual(x['items'][0]['status'],'run')
            done.extend(e['turn'] for e in x['completed'])
            size.append(len(x['completed']))
            cursor=x.get('completedNext')
            self.assertLess(len(size),5)
        self.assertEqual(size,[128,128,47])
        self.assertEqual(len(done),303)
        self.assertEqual(set(done),{deck.key('session/task'+str(i)) for i in range(303)})

    def test_history_unavailable_and_cursor_sanity(self):
        with patch.object(deck,'history',side_effect=sqlite3.OperationalError()):
            self.assertFalse(self.snapshot(0,native=True,client_version=18)['historyReady'])
        for c in (None,{},'bad',[-1,''],[True,''],[self.now+70,''],[self.now,'x'],[self.now,None]):
            self.assertEqual(deck.history_cursor(c,self.now),(self.now-60,''))
        self.assertEqual(deck.history_cursor([self.now-1200,''],self.now),(self.now-1200,''))
    def test_silent_turn_is_still_running(self):
        for age in (0,299,300,301,427,1800,3600,86400):
            with self.subTest(seconds=age):
                snapshot=self.snapshot(age)
                card=snapshot['items'][0]
                self.assertEqual((card['source'],card['status']),('turn','run'))
                self.assertEqual(card['start'],self.now-90000)
                self.assertEqual(card['turn'],deck.key('session/run-1'))
                self.assertEqual(card['change'],self.now-age)
                self.assertFalse(card['request'])
                self.assertEqual(snapshot['completed'],[])
    def test_final_states_override_old_started_event(self):
        for dbstatus,label in [('completed','done'),('failed','failed'),('interrupted','stop')]:
            with sqlite3.connect(self.db) as db:
                db.execute('update thread_turns set status=?,completed_at=?',(dbstatus,self.now-3))
            snapshot=self.snapshot(3600)
            self.assertEqual(snapshot['items'][0]['status'],label)
            self.assertEqual(len(snapshot['completed']),int(label=='done'))
    def test_unanswered_question_stays_pending(self):
        with sqlite3.connect(self.db) as db:
            db.execute('insert into thread_items values (?,?,?,?,?,?)',
                       ('session','run-1',2,'requestUserInput','q','{"status":"inProgress"}'))
        self.assertEqual(self.snapshot(3600)['items'][0]['status'],'reply')
    def test_only_event_fallback_has_quiet_threshold(self):
        with sqlite3.connect(self.db) as db:db.execute('delete from thread_turns')
        for age,status in ((300,'run'),(301,'quiet')):
            card=self.snapshot(age)['items'][0]
            self.assertEqual((card['source'],card['status']),('event',status))
    def test_latest_turn_wins_even_with_earlier_completion(self):
        with sqlite3.connect(self.db) as db:
            db.execute("update thread_turns set status='completed',completed_at=?",(self.now-600,))
            db.execute("insert into thread_turns values('session','run-2',2,'inProgress',?,null)",(self.now-500,))
        result=self.snapshot(427)
        self.assertEqual(result['items'][0]['status'],'run')
        self.assertEqual(result['items'][0]['turn'],deck.key('session/run-2'))
        self.assertEqual([item['turn'] for item in result['completed']],[deck.key('session/run-1')])

if __name__=='__main__':unittest.main()
