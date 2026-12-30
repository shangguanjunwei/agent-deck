"""Exercise the shipped command line under throwaway users, with no listener."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()/'test 用户'
        self.codex = self.home/'Codex home'
        self.root = self.home/'.codex-deck'
        self.src = self.home/'source copy'
        self.target = (self.home/'Local'/'AgentDeck' if os.name == 'nt'
                       else self.home/'.local/share/agent-deck')
        self.codex.mkdir(parents=True)
        for name in install.PAYLOAD:
            f = self.src/name
            f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(install.SOURCE/name, f)
        # No dependence on actual network interfaces or running Codex processes.
        with (self.src/'app/machine.py').open('a', encoding='utf-8') as f:
            f.write("\ndef addresses():return ['192.168.10.20']\n")
        with (self.src/'app/codex_process.py').open('a', encoding='utf-8') as f:
            f.write('\ndef desktops():return []\n')
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith('CODEX')}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                        LOCALAPPDATA=str(self.home/'Local'), CODEX_HOME=str(self.codex))
        self.original = b'# keep this exact config\r\n[features]\r\nmy_feature = false'
        self.config = self.codex/'config.toml'
        self.config.write_bytes(self.original)
        self.db = self.codex/'state_5.sqlite'

    def fixture(self, accounts=1):
        db = sqlite3.connect(self.db)
        try:
            db.execute("""create table threads (id text,name text,title text,rollout_path text,
                updated_at int,cwd text,approval_mode text,creator_user_id text,creator_account_id text,
                archived int,source text,attached_thread_parent_id text)""")
            for n in range(accounts):
                db.execute("insert into threads values (?,?,?,?,?,?,?,?,?,?,?,?)",
                           ('session-'+str(n), 'private title', 'private text', 'missing', 200-n,
                            'demo', 'on-request', 'user'+str(n), 'a', 0, 'cli', None))
            db.commit()
        finally:
            db.close()

    def invoke(self, *args, ok=True, folder=None):
        p = subprocess.run([sys.executable, '-IB', '-X', 'utf8', 'install.py', *args],
                           env=self.env, cwd=folder or self.src, stdin=subprocess.DEVNULL,
                           capture_output=True, encoding='utf-8', timeout=100)
        self.assertEqual(p.returncode == 0, ok, (p.stdout, p.stderr))
        self.assertNotIn('Traceback', p.stderr)
        return p.stdout + p.stderr

    def test_missing_database_and_malformed_input_leave_no_config(self):
        self.assertTrue(json.loads(self.invoke('check', ok=False))['problems'])
        self.invoke('install', '--no-pair', ok=False)
        self.fixture()
        self.invoke('install', '--ip', '192.168.10.90', '--no-pair', ok=False)
        self.invoke('install', ok=False)  # interactive pairing cannot leak to a pipe
        self.assertFalse(self.root.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_check_is_read_only_and_multi_account_needs_selection(self):
        self.fixture(2)
        result = self.invoke('check')
        info = json.loads(result)
        self.assertTrue(info['choose_account'])
        self.assertEqual(info['accounts'], 2)
        self.assertFalse(info['paired'])
        self.assertNotIn('private title', result)
        self.assertNotIn('session-', result)
        self.invoke('install', '--no-pair', ok=False)
        self.invoke('install', '--no-pair', '--account', '3', ok=False)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.root.exists())

    def test_session_diagnostics_redact_sql_errors(self):
        self.fixture()
        self.invoke('install', '--no-pair')
        report=json.loads(self.invoke('sessions'))
        self.assertIn('history_access',report['issues'])
        self.assertFalse(report['history_ready'])
        self.assertNotIn('private title',str(report))
        with sqlite3.connect(self.db) as db:
            db.execute('alter table threads rename to private_name')
        error=self.invoke('sessions',ok=False)
        self.assertIn('index_schema',error)
        self.assertNotIn('no such table',error)
        self.assertNotIn('private_name',error)

    def test_owned_install_replay_disable_and_other_settings(self):
        self.fixture(2)
        first = self.invoke('install', '--no-pair', '--account', '2', '--monitor-only')
        self.assertNotIn('一次性配对码', first)
        self.assertEqual((self.root/'anchor').read_text().strip(), 'session-1')
        self.assertEqual(set(p.relative_to(self.target).as_posix()
                             for p in self.target.rglob('*') if p.is_file()),
                         set(install.PAYLOAD) | {install.MARKER})
        key = (self.root/'key.pem').read_bytes()
        after = self.config.read_bytes()
        self.assertIn(b'[mcp_servers.codex_deck_link]', after)
        self.assertIn('deck_mcp.py', after.decode())
        self.assertFalse((self.codex/'hooks.json').exists())
        self.assertFalse((self.codex/'skills').exists())
        self.assertFalse((self.root/'follow-live.json').exists())
        self.assertIn('未配对', self.invoke('status', folder=self.target))
        self.invoke('install', '--no-pair')
        self.assertFalse(json.loads((self.root/'follow.json').read_text(encoding='utf-8'))['relay'])
        self.assertEqual(self.config.read_bytes(), after)
        self.assertEqual((self.root/'key.pem').read_bytes(), key)
        self.invoke('disable')
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertEqual((self.root/'key.pem').read_bytes(), key)

    def test_unowned_directory_and_other_registration_are_preserved(self):
        self.fixture()
        self.target.mkdir(parents=True)
        other = self.target/'other.txt'
        other.write_bytes(b'keep')
        self.invoke('install', '--no-pair', '--upgrade', ok=False)
        self.assertEqual(other.read_bytes(), b'keep')
        original = b'[mcp_servers.codex_deck_link]\ncommand="someone-else"\n'
        self.config.write_bytes(original)
        self.invoke('install', '--no-pair', ok=False)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse(self.root.exists())

    def test_upgrade_backs_up_program_only(self):
        self.fixture()
        self.invoke('install', '--no-pair')
        original = self.config.read_bytes()
        cert = (self.root/'cert.pem').read_bytes()
        (self.target/'README.md').write_bytes(b'original')
        self.invoke('install', '--no-pair', ok=False)
        self.assertEqual((self.target/'README.md').read_bytes(), b'original')
        self.invoke('install', '--no-pair', '--upgrade')
        copies = list(self.target.parent.glob(self.target.name+'-backup-*'))
        self.assertEqual(len(copies), 1)
        self.assertEqual((copies[0]/self.target.name/'README.md').read_bytes(), b'original')
        self.assertEqual((self.target/'README.md').read_bytes(), (self.src/'README.md').read_bytes())
        self.assertEqual((self.root/'cert.pem').read_bytes(), cert)
        self.assertEqual(self.config.read_bytes(), original)

    @unittest.skipIf(os.name == 'nt', 'Symlink privileges vary on Windows')
    def test_linked_config_or_target_preserved(self):
        self.fixture()
        moved = self.codex/'real-config.toml'
        self.config.rename(moved)
        self.config.symlink_to(moved)
        self.invoke('install', '--no-pair', ok=False)
        self.assertEqual(moved.read_bytes(), self.original)
        self.config.unlink()
        moved.rename(self.config)
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(self.codex, target_is_directory=True)
        self.invoke('install', '--no-pair', ok=False)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.config.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()
