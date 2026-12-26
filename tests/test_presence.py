"""The paired foreground client's last successful state response is the only lease."""
from pathlib import Path
from unittest.mock import patch
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import deck

class Presence(unittest.TestCase):
    def setUp(self):
        for p in [patch.multiple(deck,phone='paired',lastphone=0,seen=dict(version=None,seen=0,closed=[]),
                                 pending={},on_desktop={}),patch.object(deck.machine,'write_private')]:
            p.start();self.addCleanup(p.stop)
        self.wall=60000;self.mono=1000
        for k,value in [('time',lambda:self.wall),('monotonic',lambda:self.mono)]:
            p=patch.object(deck.time,k,value)
            p.start();self.addCleanup(p.stop)
    def test_hard_limit_sleep_and_rollback(self):
        self.assertFalse(deck.phone_online())
        deck.record_poll('paired','A',999,18,True)
        for wall,mono,live in [(0,0,True),(8.9,8.9,True),(9,9,False),(7200,0,False),
                               (1,100,False),(-3,2,False)]:
            self.wall=60000+wall;self.mono=1000+mono
            self.assertEqual(deck.phone_online(),live)
    def test_no_false_presence(self):
        deck.record_poll('paired','A',990,18,True)
        self.assertFalse(deck.phone_online())
        deck.record_poll('old pairing','A',998,18,True)
        self.assertFalse(deck.phone_online())
        deck.record_poll('paired','A',998,18,True)
        deck.away('A')
        deck.record_poll('paired','A',999,18,True)
        self.assertFalse(deck.phone_online())
        deck.record_poll('paired','B',999,18,True)
        deck.away('A')
        self.assertTrue(deck.phone_online())
        deck.record_poll('paired','B',1000,18,False)
        deck.record_poll('paired','B',999,18,True)
        self.assertFalse(deck.phone_online())
    def test_queued_request_requires_delivery_once(self):
        deck.pending.update(first={},second={},third={})
        result={'items':[{'request':{'id':'first'},'additional':[{'id':'second'},{'id':'third','desktopOnly':True}]}]}
        deck.record_poll('paired','A',995,18,False,result)
        self.assertFalse(any(deck.pending.values()))
        deck.record_poll('paired','A',998,18,True,result)
        deck.away('A')
        self.assertEqual(deck.pending,dict(first={'offered':True},second={'offered':True},third={}))
        self.assertEqual(deck.PHONE_SECONDS,1800)
