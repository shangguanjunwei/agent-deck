"""Codex-only registration and lifetime tests. No changes to the user's settings."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
import codex_process as proc
import deck_mcp
import follow
import link_state as state


class Registration(unittest.TestCase):
    def test_reversible_and_idempotent(self):
        for raw in (b'',b'# test',b'other=1\r\n# keep',b'[mcp_servers.editor]\ncommand="real"\n'):
            with self.subTest(example=raw):
                enabled=follow.change(raw,True)
                self.assertEqual(follow.registered(enabled),follow.registration())
                self.assertEqual(follow.change(enabled,True),enabled)
                self.assertEqual(follow.change(enabled,False),raw)
                self.assertEqual(follow.change(raw,False),raw)

    def test_only_our_table(self):
        initial=b'[mcp_servers.other]\ncommand="other"\n'
        after=b'[features]\nexample=false\n'
        combined=follow.change(initial,True)+after
        self.assertEqual(follow.change(combined,False),initial+after)
        for raw in (b'[mcp_servers.codex_deck_link]\ncommand="someone-else"\n',b'[malformed\n'):
            for enabled in (True,False):
                with self.assertRaises(ValueError):follow.change(raw,enabled)

    def test_optional_and_tool_free(self):
        self.assertFalse(follow.registration()['required'])
        self.assertEqual(deck_mcp.message({'method':'tools/list'}),{'tools':[]})
        self.assertIsNone(deck_mcp.message({'method':'tools/call'}))
        with patch.object(state,'summary',return_value={'ready':True}):
            status=deck_mcp.message(dict(method='resources/read',params=dict(uri=deck_mcp.URI)))
            self.assertEqual(status['contents'][0]['text'],'{"ready": true}')
            self.assertIsNone(deck_mcp.message(dict(method='resources/read',params=dict(uri='file:///x'))))

    def test_other_config_not_hidden_between_markers(self):
        raw=follow.change(b'',True).replace(follow.END.encode(),b'[unrelated]\na=1\n'+follow.END.encode())
        with self.assertRaises(ValueError):follow.change(raw,False)


class Owners(unittest.TestCase):
    def test_pid_reuse_and_missing_owner(self):
        with patch.object(proc,'born',return_value=310):
            live=proc.reference(82,'desktop')
            self.assertEqual(state.owners({'owners':[live,dict(live,created=2),None,{},dict(live,pid=0)]}),[live])
            self.assertFalse(proc.alive({'pid':True,'created':310}))

    def test_only_codex_ancestry(self):
        tree=[(42,41),(41,40),(40,1)]
        paths={42:'/bin/codex',41:'/bin/zsh',40:'/demo/GUI'}
        with patch.object(proc,'processes',return_value=tree),patch.object(proc,'path',side_effect=paths.get), \
             patch.object(proc,'is_desktop',side_effect=lambda s:s=='/demo/GUI'), \
             patch.object(proc,'born',return_value=101),patch.object(proc.os,'getppid',return_value=42):
            self.assertEqual(proc.from_client()['kind'],'session')
            paths[41]='/demo/GUI'
            self.assertEqual(proc.from_client(),dict(pid=41,created=101,kind='desktop'))
            paths[41]='/bin/zsh'
            paths[42]='/tmp/not-codex'
            paths[40]='/tmp/other'
            self.assertIsNone(proc.from_client())

    def test_windows_app_distinct_from_bundled_cli(self):
        p=r'C:\Program Files\WindowsApps\OpenAI.Codex_1.0_x64__demo\app'
        self.assertTrue(proc.windows_desktop(p+r'\Codex.exe'))
        self.assertFalse(proc.windows_desktop(p+r'\resources\codex.exe'))
        self.assertFalse(proc.windows_desktop(p+r'\helper.exe'))

    def test_internal_launch_does_not_recurse(self):
        with patch.dict(os.environ,{'CODEX_DECK_INTERNAL':'1'}),patch.object(state,'attach') as attach:
            deck_mcp.activate()
            attach.assert_not_called()

    def test_no_credential_or_prompt_in_worker_environment(self):
        with patch.dict(os.environ,{'CODEX_THREAD_ID':'id','OPENAI_API_KEY':'key','PROMPT':'prompt'}):
            env=state.safe_env()
            self.assertFalse({'CODEX_THREAD_ID','OPENAI_API_KEY','PROMPT'} & env.keys())
            self.assertEqual(env.get('CODEX_DECK_INTERNAL'),'1')


if __name__=='__main__':unittest.main()
