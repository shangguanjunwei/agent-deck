"""The desktop and phone use the same pending record. No tools are executed here."""
import json
from pathlib import Path
import sqlite3
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'app'))
import deck



class NativeNotice(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('create table thread_items(thread_id,turn_id,rollout_ordinal,item_type,item_id,item_json)')
        self.n=0

    def insert(self,kind,ident,obj):
        self.n+=1
        self.db.execute("insert into thread_items values('T','1',?,?,?,?)",(self.n,kind,ident,json.dumps(obj)))

    def ask(self,key,qs):
        self.insert('agentMessage',key,dict(delivery='async',questions=qs,text='private unrelated message'))

    def answer(self,key,index):
        body=json.dumps([dict(questionItemId=json.dumps(['request_user_input_async',key,index]),answer='ok')])
        self.insert('userMessage','u'+str(index),dict(content=[dict(type='text',
                 text='<send_user_message_question_reply>\n'+body+'\n</send_user_message_question_reply>')]))

    def notices(self):
        return deck.questions.open_items(self.db,'T','1',True)

    def test_only_exact_pending_questions(self):
        self.ask('a',[dict(title='哪台？',options=['Mac','其他']),dict(title='声音？',options=[])])
        self.ask('b',[dict(title='哪台？',options=['Mac','其他'])])
        all_prompts=self.notices()
        self.assertEqual(len(all_prompts),3)
        self.assertEqual(len({v['id'] for v in all_prompts}),3)
        for v in all_prompts:
            self.assertRegex(v['id'],'^[0-9a-f]{32}$')
            self.assertTrue(v['desktopOnly'] and v['nativeQuestion'])
            self.assertEqual(v['expires'],0)
            self.assertNotIn('questions',v)
            self.assertNotIn('private',v['text'])
            self.assertFalse(deck.decide(v['id'],'allow'))
        self.answer('ignored',0)
        self.answer('a',1)
        self.assertEqual(self.notices(),[all_prompts[0],all_prompts[2]])
        self.answer('b',0)
        self.assertEqual(self.notices(),[all_prompts[0]])
        self.answer('a',0)
        self.assertEqual(self.notices(),[])
        self.assertFalse(deck.questions.outstanding(self.db,'T','1'))

    def test_private_or_malformed_question_shows_generic_text(self):
        self.ask('p',[dict(title='private',isSecret=True),dict(title='private 密码'),
                      dict(title='private',options=['\x01']),dict(title='private',options=['API Key'])])
        self.assertEqual(len(self.notices()),4)
        self.assertNotIn('private',str(self.notices()))
        self.assertEqual(deck.questions.open_items(self.db,'T','1'),[True])

    def test_resolved_native_input_supersedes_open_record(self):
        self.insert('requestUserInput','r',dict(status='inProgress',questions=[dict(question='选哪项？',options=[{'label':'A'}])]))
        self.assertIn('1. A',self.notices()[0]['text'])
        self.insert('requestUserInput','r',dict(status='completed'))
        self.assertEqual(self.notices(),[])


if __name__=='__main__':unittest.main()
