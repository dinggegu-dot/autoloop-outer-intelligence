"""临时合成资料与断线替身用于验证新接口的只读边界。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from server import Handler
from superagent.goal_team_records import public_live_activity
from superagent.local_references import MAX_FILE_BYTES, MAX_TOTAL_EXCERPT_CHARS, inspect_local_path, validate_templates
from workbench import Problem


class LocalReferenceBoundaryTest(TestCase):
    def test_recursive_walk_and_direct_reads_share_sensitive_component_rules(self):
        with TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            project = home / 'notes'
            project.mkdir()
            denied = (
                project / 'KEYCHAINS' / 'sample.md',
                home / 'LIBRARY' / 'application support' / 'AUTOLOOP' / 'sample.md',
                project / '.archive' / 'sample.md',
                project / 'store.SQLITE3-WAL',
            )
            for item in denied:
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_text('合成受保护内容', encoding='utf-8')
            visible = project / 'brief.md'
            visible.write_text('合成公开说明', encoding='utf-8')
            alias = home / 'alias'
            alias.symlink_to(project, target_is_directory=True)
            expected = inspect_local_path(str(home), home=home)
            self.assertEqual([item['name'] for item in expected['files']], ['notes/brief.md'])
            for item in (*denied, alias / visible.name):
                with self.subTest(item=item.name), self.assertRaises(Problem):
                    inspect_local_path(str(item), home=home)
            self.assertEqual(visible.read_text(encoding='utf-8'), '合成公开说明')

    def test_only_bounded_regular_text_is_previewed(self):
        with TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            for number in range(4):
                (home / f'public-{number}.md').write_text('合成文本' * 1200, encoding='utf-8')
            large = home / 'oversize.md'
            large.write_bytes(b'x' * (MAX_FILE_BYTES + 1))
            fifo = home / 'pipe.md'
            os.mkfifo(fifo)
            protected = home / 'sample.md'
            protected.write_text('-----BEGIN ' + 'PRIVATE KEY-----\n合成占位', encoding='utf-8')
            first = home / 'copy-a.md'
            first.write_text('合成别名样本', encoding='utf-8')
            os.link(first, home / 'copy-b.md')

            result = inspect_local_path(str(home), home=home)
            self.assertEqual([row['name'] for row in result['files']], [f'public-{n}.md' for n in range(4)])
            self.assertLessEqual(sum(len(row['excerpt']) for row in result['files']), MAX_TOTAL_EXCERPT_CHARS)
            for path in (large, fifo, protected, first):
                with self.subTest(path=path.name), self.assertRaises(Problem):
                    inspect_local_path(str(path), home=home)
            with self.assertRaises(Problem):
                inspect_local_path(str(home), home=home, max_files=True)

    def test_scan_limit_counts_directories_as_well_as_files(self):
        with TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            for name in ('a', 'b', 'c', 'd'):
                (home / name).mkdir()
            with patch('superagent.local_references.MAX_SCAN_ENTRIES', 3):
                result = inspect_local_path(str(home), home=home)
            self.assertEqual(result['files'], [])
            self.assertIn('目录条目超过 3 个', result['skipped'][-1]['reason'])

    def test_template_rejects_non_utf8_text_before_persistence(self):
        with self.assertRaises(Problem):
            validate_templates([{'id': 'synthetic', 'name': '合成模板', 'goal': chr(0xD800)}])


class OuterEndpointBoundaryTest(TestCase):
    @staticmethod
    def handler(path, *, session=True):
        request = Handler.__new__(Handler)
        request.path = path
        request.local = lambda: True
        request.session = lambda: session
        request.server = SimpleNamespace(workbench=SimpleNamespace(
            outer_enabled=True, outer_workbench_entry=True, outer=lambda: None,
        ))
        request.json_response = Mock()
        return request

    def test_get_session_and_new_endpoint_query_shapes(self):
        ticket = 'wb-' + 'a' * 32
        for route in ('/api/outer/stream', '/api/outer/team-stats', '/api/outer/templates'):
            request = self.handler(route, session=False)
            request.do_GET()
            self.assertEqual(request.json_response.call_args.args[1], 403)
        for route in (f'/api/outer/stream?ticket_id={ticket}&ticket_id={ticket}',
                      '/api/outer/stream?ticket_id=', '/api/outer/stream?unknown=1',
                      '/api/outer/team-stats?days=30&days=31', '/api/outer/team-stats?days=0366',
                      '/api/outer/templates?unknown=1'):
            request = self.handler(route)
            request.do_GET()
            self.assertEqual(request.json_response.call_args.args[1], 400, route)

    def test_disconnect_returns_stream_slot(self):
        request = self.handler('/api/outer/stream')
        request.connection = Mock()
        request.send_response = Mock()
        request.send_header = Mock()
        request.end_headers = Mock()
        request.wfile = Mock()
        request.wfile.write.side_effect = BrokenPipeError
        slots = BoundedSemaphore(1)
        with patch('server.OUTER_STREAM_SLOTS', slots), patch('outer_channels.dispatch', return_value=[]):
            self.assertTrue(slots.acquire(blocking=False))
            request.stream_outer()
            self.assertEqual(request.json_response.call_args.args[1], 503)
            slots.release()
            request.stream_outer()
            request.wfile.write.assert_called_once()
            self.assertTrue(request.close_connection)
            self.assertTrue(slots.acquire(blocking=False))
            slots.release()

    def test_live_blind_projection_hides_role_details_and_verifier_text(self):
        task = {'status': 'executing', 'goal_execution': {
            'assignments': [{'state': 'dispatched', 'role_calls': [
                {'role': 'implementer', 'model': 'synthetic-model', 'runtime': 'synthetic-runner', 'status': 'reserved'},
            ]}],
            'outer': {'acceptance_contract': {'criteria': [{'required': True, 'verifier_id': 'blind-projection'}]}},
            'validation': {'passed': False, 'checks': [{'status': 'FAIL', 'description': '合成应隐藏详情'}]},
        }}
        live = public_live_activity(task)
        self.assertTrue(live['active'])
        self.assertTrue(live['blind_redacted'])
        for name in ('role', 'role_label', 'runtime', 'model', 'effort', 'started_at', 'role_elapsed_seconds',
                     'latest_check', 'completed_roles', 'total_role_limit', 'local_fast_repairs'):
            self.assertIsNone(live[name], name)
