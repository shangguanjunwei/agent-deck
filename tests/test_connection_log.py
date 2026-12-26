"""Run via python3 -IB tests/test_connection_log.py. All files are temporary."""
import contextlib, io, json, os, stat, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import connection_log as log

class ConnectionTest(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder=Path(d.name)
        self.book=log.Journal(self.folder,'127.0.0.1')
        self.probe='18fe12de412b4132'
        self.data={'rid':self.probe,'pms':log.now()-4900,'diag':[dict(t=log.now()-4900,e='start',n='wifi')]}

    def events(self):return list(log.records(self.folder,'events'))

    def test_gap_and_recovery(self):
        j=self.book
        j.received({'version':13},13)
        j.last-=12;j.last_at-=12000
        j.tick();j.tick()
        self.assertEqual((self.probe,True),j.received(self.data,14))
        self.assertEqual((self.probe,True),j.received(self.data,14))
        j.sent(self.probe,200,time.monotonic(),True)
        rows=self.events()
        types=[x['event'] for x in rows]
        for label in ('gap','address_present','resumed','phone'):
            self.assertEqual(types.count(label),1)
        out=io.StringIO()
        with contextlib.redirect_stdout(out):log.report(self.folder)
        self.assertIn('手机应用启动',out.getvalue())
        self.assertIn(self.probe,out.getvalue())
        self.assertIn('手机时间约比电脑慢',out.getvalue())

    def test_address_pause_and_errors(self):
        j=self.book
        j.received(self.data,14)
        j.last-=15;j.last_at-=15000;j.last_tick-=15000
        with patch('connection_log.socket.socket',side_effect=OSError('PRIVATE')):
            j.tick()
        j.sent(self.probe,503,time.monotonic(),True)
        j.sent(self.probe,200,time.monotonic()-3,True)
        j.sent(self.probe,200,time.monotonic(),False)
        row={'event':'phone','ts':log.now(),'detail':dict(e='failed',t=log.now(),n='wifi',s='read',c='timeout',r=self.probe)}
        index={e['rid']:e for e in log.records(self.folder,'polls')}
        self.assertIn('电脑回包失败',log.describe(row,index))
        types={x['event'] for x in self.events()}
        self.assertTrue({'address_unavailable','slow','server_error','write_failed','monitor_pause'}<=types)
        self.assertNotIn('PRIVATE',str(self.events()))

    def test_input_is_allowlisted(self):
        row=self.data['diag'][0]
        for v in ({'note':'private'}, {'r':'private'}, {'e':3}, {'n':['wifi']}, {'s':{}},
                  {'c':'private'}, {'h':10000}, {'t':False}, {'d':-1}, {'a':1.5}):
            self.assertIsNone(log.clean_report(dict(row,**v)))
        for batch in ([row]*4,{'unexpected':'private'},[row,{'e':'private'}]):
            self.assertFalse(self.book.received(dict(self.data,diag=batch),14)[1])
        self.assertNotIn('private',str(self.events()))
        self.assertFalse(any(x['event']=='phone' for x in self.events()))

    def test_rotate_and_parse_partial(self):
        with patch.dict(log.LIMITS,{'events':600,'polls':900}):
            for i in range(110):
                self.book.note('alive',last=i)
                self.book.sent(self.probe,200,time.monotonic(),True)
            for kind in log.LIMITS:
                for path in log.journal_files(self.folder,kind):
                    self.assertLessEqual(path.stat().st_size,log.LIMITS[kind])
                    if os.name!='nt':self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
            path=log.journal_files(self.folder,'events')[1]
            with path.open('a') as f:f.write('{"broken"')
            self.assertEqual(self.events()[-1]['last'],109)
            self.assertLess(len(self.events()),110)

    def test_storage_failure_does_not_ack(self):
        j=self.book
        with patch('connection_log.os.open',side_effect=OSError()), contextlib.redirect_stderr(io.StringIO()):
            rid,ack=j.received(self.data,14)
            self.assertFalse(ack)
            j.sent(rid,200,time.monotonic(),True)
        self.assertTrue(j.received(self.data,14)[1])
        # The first write after recovery is the next request, before the phone batch.
        self.assertTrue(any(x.get('lost') for x in log.records(self.folder,'polls')))

if __name__=='__main__':unittest.main()
