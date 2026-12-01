"""Validate the host side of the Antigravity role contract."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from superagent.goal_antigravity import _apply, _inputs, _verification_node, run_sandboxed_verifications
from superagent.goal_team_handoff import draft_read_recorded


class AntigravityArtifactsTest(TestCase):
    def test_edits_only_apply_to_the_provided_text_snapshot(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            (workspace / 'known.txt').write_text('original')
            (workspace / 'binary.png').write_bytes(b'\xff\xfe')
            before, provided, occupied = _inputs(workspace)
            valid = {'path': 'known.txt', 'action': 'write', 'content': 'new'}
            for change in [
                {'path': '../outside.txt', 'action': 'write', 'content': 'new'},
                {'path': 'binary.png', 'action': 'delete', 'content': ''},
                {'path': 'agents.md', 'action': 'write', 'content': 'new'},
                {'path': 'KNOWN.txt', 'action': 'write', 'content': 'new'},
            ]:
                with self.subTest(path=change['path']), self.assertRaises(ValueError):
                    _apply(workspace, before, occupied, provided, [valid, change])
                self.assertEqual((workspace / 'known.txt').read_text(), 'original')
            _apply(workspace, before, occupied, provided, [valid])
            self.assertEqual((workspace / 'known.txt').read_text(), 'new')
            self.assertEqual((workspace / 'binary.png').read_bytes(), b'\xff\xfe')

    def test_candidate_receipt_does_not_substitute_for_a_codex_tool(self):
        files = {'sample.txt': 'a' * 64}
        tools = [{'name': 'antigravity_context', 'settled': True, 'paired': True, 'status': 'completed',
                  'exit_code': 0, 'candidate_reads': [{'path': 'sample.txt', 'sha256': files['sample.txt']}]}]
        self.assertTrue(draft_read_recorded(tools, files, ['sample.txt'], antigravity=True))
        self.assertFalse(draft_read_recorded(tools, files, ['sample.txt']))
        self.assertFalse(draft_read_recorded(tools, {'sample.txt': 'b' * 64}, ['sample.txt'], antigravity=True))

    def test_executable_checks_never_launch_without_seatbelt(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            (workspace / 'test_local.py').write_text('import unittest\n')
            requests = [{'kind': 'python_unittest', 'target': 'test_local.py'}]
            with patch('superagent.goal_antigravity.sys.platform', 'linux'), patch(
                    'superagent.goal_antigravity.subprocess.Popen') as launch:
                receipt, = run_sandboxed_verifications(workspace, requests)
            launch.assert_not_called()
            self.assertEqual(receipt['exit_code'], -1)

    def test_node_resolution_works_with_a_restricted_service_path(self):
        with TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            node = home / '.local/node/bin/node'
            node.parent.mkdir(parents=True)
            node.touch(mode=0o700)
            real_stat = Path.stat

            def stat_path(path, *args, **kwargs):
                if path in (Path('/opt/homebrew/bin/node'), Path('/usr/local/bin/node')):
                    raise FileNotFoundError(path)
                return real_stat(path, *args, **kwargs)

            with patch('superagent.goal_antigravity.shutil.which', return_value=None), patch(
                    'superagent.goal_antigravity._owner_home', return_value=home), patch.object(Path, 'stat', stat_path):
                self.assertEqual(_verification_node(), node)
                node.chmod(0o777)
                with self.assertRaises(ValueError):
                    _verification_node()

    @skipUnless(sys.platform == 'darwin' and os.environ.get('GOAL_CHECKS_REAL_SEATBELT') == '1' and shutil.which('node'),
                '需要选择 macOS 上的实际 Seatbelt 和 Node 验证')
    def test_supported_runtimes_read_isolated_candidate(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory).resolve()
            (workspace / 'value.txt').write_text('synthetic')
            (workspace / 'test_local.py').write_text('''
from pathlib import Path
import unittest

class CandidateTest(unittest.TestCase):
    def test_fixture(self):
        self.assertEqual(Path('value.txt').read_text(), 'synthetic')
        with self.assertRaises(PermissionError):
            Path('value.txt').write_text('changed')
''')
            (workspace / 'test_local.mjs').write_text('''
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';
test('reads the synthetic fixture', () => assert.equal(readFileSync('value.txt', 'utf8'), 'synthetic'));
''')
            requests = [
                {'kind': 'python_unittest', 'target': 'test_local.py'},
                {'kind': 'node_syntax', 'target': 'test_local.mjs'},
                {'kind': 'node_test', 'target': 'test_local.mjs'},
            ]
            receipts = run_sandboxed_verifications(workspace, requests)
            self.assertEqual([receipt['exit_code'] for receipt in receipts], [0, 0, 0], receipts)
            self.assertEqual((workspace / 'value.txt').read_text(), 'synthetic')
