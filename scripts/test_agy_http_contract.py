"""隔离合成数据，走工作台 HTTP handler 的授权及响应边界。"""
from concurrent.futures import ThreadPoolExecutor
import io
from importlib.util import module_from_spec, spec_from_file_location
from http.client import HTTPResponse
import os
import runpy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, PropertyMock, patch
from uuid import uuid4

import formal_outer_canary
from formal_outer_canary import OuterCanary, valid_command
from prepare_formal_canary import backend

BOARD = Path(__file__).resolve().parents[1] / '网页工作台'
sys.path.insert(0, str(BOARD))
from outer_decision_http import DecisionBoards, valid_decision_request
from server import Handler
from workbench import Store, Workbench, now


class SyntheticConnection:
    def __init__(self, request):
        self.request = request
        self.response = io.BytesIO()

    def makefile(self, *_):
        return io.BytesIO(self.request)

    def sendall(self, data):
        self.response.write(data)


class DecisionContractTest(unittest.TestCase):
    prefix = '/api/outer/'
    ticket_id = 'wb-' + 'a' * 32
    other_ticket = 'wb-' + 'b' * 32
    first_browser = '1' * 32
    second_browser = '2' * 32

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.store = Store(Path(scratch.name))
        wb = Workbench(store=self.store, hub=object(), outer_enabled=True)
        self.server = SimpleNamespace(
            workbench=wb, server_address=('127.0.0.1', 18000), server_port=18000, session_token='fixture-session',
            csrf='fixture-csrf', task_actions=threading.Lock(),
        )
        self.generation = {
            'ticket_id': self.ticket_id, 'revision': 4, 'board_session': self.first_browser,
        }
        self.seed_ticket(self.ticket_id, 'owner')
        self.seed_ticket(self.other_ticket, 'separate-owner')

    def seed_ticket(self, ticket_id, actor):
        stamp = now()
        original = ticket_id + '-original'
        ticket = {
            'id': ticket_id, 'revision': 4, 'status': 'AWAITING_CLARIFICATION', 'allow_model_input': True,
            'question': {'question_id': 'fixture-question'},
            'task_id': None, 'original_request_refs': [original],
        }
        goal = '重构活动报告的网页界面、后端并行编排和双端飞书推送。整理迁移范围与隔离确认。'
        record = {'workbench_request': {'goal': goal, 'acceptance': '输出一份合成活动页面。'}}
        with self.store.connect() as db:
            db.execute('INSERT INTO outer_tickets VALUES(?,?,?,?,?)',
                       (ticket_id, 'default', actor, json.dumps(ticket), stamp))
            db.execute('''INSERT INTO outer_events
                       (id,source,tenant,source_event_id,actor,ticket,body,state,received_at)
                       VALUES (?,'web','default',?,?,?,?,'DONE',?)''',
                       (original, original, actor, ticket_id, json.dumps(record), stamp))

    def update_ticket(self, **changes):
        with self.store.connect() as db:
            row = db.execute('SELECT body FROM outer_tickets WHERE id=?', (self.ticket_id,)).fetchone()
            ticket = {**json.loads(row[0]), **changes}
            db.execute('UPDATE outer_tickets SET body=? WHERE id=?', (json.dumps(ticket), self.ticket_id))

    def request(self, route, payload=None, *, session=True, csrf='fixture-csrf', peer='127.0.0.1'):
        cookie = 'Cookie: odyssey_session_18000=fixture-session\r\n' if session else ''
        headers = f'Host: 127.0.0.1:18000\r\n{cookie}'
        body = payload if isinstance(payload, bytes) else b'' if payload is None else json.dumps(payload).encode()
        method = 'GET' if payload is None else 'POST'
        if payload is not None:
            headers += (f'Origin: http://127.0.0.1:18000\r\nX-Odyssey-CSRF: {csrf}\r\n'
                        f'Content-Type: application/json\r\nContent-Length: {len(body)}\r\n')
        wire = SyntheticConnection(f'{method} {route} HTTP/1.0\r\n{headers}\r\n'.encode('latin1') + body)
        with patch.object(Handler, 'log_request'):
            Handler(wire, (peer, 34567), self.server)
        headers, response = wire.response.getvalue().split(b'\r\n\r\n', 1)
        return int(headers.split()[1]), json.loads(response)

    def generate(self, **changes):
        return self.request(self.prefix + 'decision_board', {**self.generation, **changes})

    def confirm(self, board, **changes):
        body = {'board_id': board['board_id'], 'use_all_recommended': True, 'board_session': self.first_browser}
        return self.request(self.prefix + 'decision_board_submit', {**body, **changes})

    def test_endpoint_guards_and_validator_parity(self):
        for name in ('agy-status', 'steward-insights'):
            self.assertEqual(self.request(self.prefix + name, session=False)[0], 403)
            self.assertEqual(self.request(self.prefix + name + '?extra=x')[0], 400)
            self.assertEqual(self.request(self.prefix + name)[0], 200)
        route = self.prefix + 'decision_board'
        self.assertEqual(self.request(route, self.generation, session=False)[0], 403)
        self.assertEqual(self.request(route, self.generation, csrf='é')[0], 403)
        self.assertEqual(self.request(route + '?extra=x', self.generation)[0], 400)
        for name, body, valid in (
            ('decision_board', self.generation, True),
            ('decision_board', {**self.generation, 'revision': True}, False),
            ('decision_board', {**self.generation, 'round_index': True}, False),
            ('decision_board', {**self.generation, 'round_index': 3}, False),
            ('decision_board', {**self.generation, 'board_session': 'invalid'}, False),
            ('decision_board', {**self.generation, 'goal': '客户附带内容'}, False),
            ('decision_board', {**self.generation, 'revision': 2**53}, False),
        ):
            self.assertEqual(valid_decision_request(name, body), valid)
            self.assertEqual(valid_command(name, body), valid)
        gateway = OuterCanary.__new__(OuterCanary)
        proxy = SimpleNamespace(
            path='/api/outer-canary/decision_board?extra=1',
            json_response=lambda body, status: (status, body),
        )
        with patch.object(gateway, 'forward') as forward:
            self.assertEqual(gateway.post(proxy, '/api/outer-canary/decision_board', self.generation)[0], 400)
            forward.assert_not_called()

    def test_current_question_ownership_and_one_use(self):
        self.assertEqual(self.generate(ticket_id=self.other_ticket)[0], 404)
        self.assertEqual(self.generate(revision=5)[0], 409)
        self.assertEqual(self.generate(round_index=2)[0], 409)
        status, initial = self.generate()
        self.assertEqual(status, 200, initial)
        status, current = self.generate()
        self.assertEqual(status, 200, current)
        board = current['board']
        self.assertEqual(self.confirm(initial['board'])[0], 404)
        self.assertEqual(self.confirm(board, board_session=self.second_browser)[0], 404)
        self.assertEqual(self.confirm(board, board_session='unknown')[0], 400)
        self.assertEqual(self.confirm(board, use_all_recommended=1)[0], 400)
        qid = board['load_bearing_questions'][0]['question_id']
        self.assertEqual(self.confirm(board, selections={qid: 'valid-format'})[0], 400)
        self.assertEqual(self.confirm(board, custom_notes={qid: '字' * 301})[0], 400)
        self.assertEqual(self.confirm(board, custom_notes={'unknown': '合成内容'})[0], 400)
        self.assertEqual(self.confirm(board, use_all_recommended=False)[0], 400)
        status, response = self.confirm(board, custom_notes={qid: '合成补充说明'})
        self.assertEqual(status, 200, response)
        self.assertEqual(response['confirmed']['ticket_id'], self.ticket_id)
        self.assertIn('合成补充说明', response['confirmed']['formatted_clarification_text'])
        self.assertEqual(self.confirm(board)[0], 404)
        self.assertEqual(self.confirm(self.generate()[1]['board'], allow_model_input=True)[0], 400)

    def test_decision_board_requires_original_request_consent_and_open_question(self):
        self.update_ticket(allow_model_input=False)
        self.assertEqual(self.generate()[0], 409)
        self.update_ticket(allow_model_input=True)
        status, generated = self.generate()
        self.assertEqual(status, 200, generated)
        self.update_ticket(needs_model_consent=True)
        self.assertEqual(self.confirm(generated['board'])[0], 409)
        self.update_ticket(needs_model_consent=False, question={
            'question_id': 'fixture-question', 'answer_status': 'ANSWERED',
        })
        self.assertEqual(self.confirm(generated['board'])[0], 409)
        self.assertEqual(self.generate()[0], 409)

    def test_rechecks_question_and_blind_contract(self):
        board = self.generate()[1]['board']
        self.update_ticket(question={'question_id': 'new-question'})
        self.assertEqual(self.confirm(board)[0], 409)
        self.update_ticket(acceptance_contract={'criteria': [{'verifier_id': 'blind-projection', 'required': True}]})
        self.assertEqual(self.generate()[0], 409)

    def test_steward_reads_only_owner_non_blind_returns(self):
        feedback = '合成批注，补全公开活动示例的验收记录'
        for ticket_id, reason, blind in (
            (self.ticket_id, feedback, False), (self.other_ticket, '其他所有者的合成批注', False),
        ):
            task = {'id': ticket_id, 'goal_execution': {
                'outer': {'acceptance_contract': {
                    'criteria': [{'verifier_id': 'blind-projection', 'required': True}] if blind else [],
                }},
                'artifact_reviews': [{'state': 'returned', 'reason': reason}] * 2,
            }}
            with self.store.connect() as db:
                db.execute('INSERT INTO tasks VALUES(?,?,?,?)', (ticket_id, str(uuid4()), json.dumps(task), now()))
        status, result = self.request(self.prefix + 'steward-insights')
        self.assertEqual(status, 200, result)
        self.assertEqual(result['checked_returns'], 2)
        self.assertIn(feedback, result['insights'][0]['rationale'])
        self.update_ticket(acceptance_contract={'criteria': [{'verifier_id': 'blind-projection'}]})
        status, result = self.request(self.prefix + 'steward-insights')
        self.assertEqual(status, 200, result)
        self.assertEqual(result, {'checked_returns': 0, 'insights': []})

    def test_two_rounds_preserve_first_answers_and_replace_only_current_board(self):
        from superagent.agy_sdk.agents import SuperAgentOrchestrator

        plan_ticket = SuperAgentOrchestrator.plan_ticket

        async def plan_with_five_questions(orchestrator, **inputs):
            unknowns = [{
                'item_id': f'fixture-choice-{number}', 'topic': f'合成决定 {number}',
                'tier': 'L2_LOAD_BEARING', 'default_decision': '按合成验收条件推进',
            } for number in range(1, 6)]
            return await plan_ticket(orchestrator, explicit_unknowns=unknowns, **inputs)

        with patch.object(SuperAgentOrchestrator, 'plan_ticket', plan_with_five_questions):
            status, first = self.generate()
            self.assertEqual(status, 200, first)
            self.assertEqual(len(first['board']['load_bearing_questions']), 4)
            self.assertEqual(self.confirm(first['board']), (200, {'ok': True, 'next_round_index': 2}))
            status, second = self.generate(round_index=2)
            self.assertEqual(status, 200, second)
            status, latest = self.generate(round_index=2)
            self.assertEqual(status, 200, latest)
        self.assertEqual(len(latest['board']['load_bearing_questions']), 1)
        self.assertEqual(self.confirm(second['board'])[0], 404)
        status, completed = self.confirm(latest['board'])
        self.assertEqual(status, 200, completed)
        self.assertEqual(len(completed['confirmed']['answers']), 5)
        self.assertEqual(self.generate(round_index=2)[0], 409)

    def test_expiration_during_second_round_does_not_republish_first(self):
        from superagent.agy_sdk.agents import SuperAgentOrchestrator

        plan_ticket = SuperAgentOrchestrator.plan_ticket
        entered, release = threading.Event(), threading.Event()
        clock = [100.0]

        async def plan_with_pause(orchestrator, **inputs):
            if inputs['round_index'] == 2:
                entered.set()
                if not release.wait(timeout=5):
                    raise RuntimeError('test did not release the second planner')
            unknowns = [{
                'item_id': f'expiry-choice-{number}', 'topic': f'合成决定 {number}',
                'tier': 'L2_LOAD_BEARING', 'default_decision': '按合成验收条件推进',
            } for number in range(1, 6)]
            return await plan_ticket(orchestrator, explicit_unknowns=unknowns, **inputs)

        with patch.object(SuperAgentOrchestrator, 'plan_ticket', plan_with_pause), \
                patch('outer_decision_http.time', SimpleNamespace(monotonic=lambda: clock[0])), \
                ThreadPoolExecutor(max_workers=1) as executor:
            status, first = self.generate()
            self.assertEqual(status, 200, first)
            self.assertEqual(self.confirm(first['board']), (200, {'ok': True, 'next_round_index': 2}))
            future = executor.submit(self.generate, round_index=2)
            try:
                self.assertTrue(entered.wait(timeout=5))
                clock[0] += DecisionBoards.ttl_seconds
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5)[0], 409)
            self.assertEqual(self.generate(round_index=2)[0], 409)
            self.assertEqual(self.generate()[0], 200)

    def test_formatting_is_local_and_original_submit_enforces_model_consent(self):
        board = self.generate()[1]['board']
        status, formatted = self.confirm(board)
        self.assertEqual(status, 200, formatted)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outer_events').fetchone()[0], 2)
        self.update_ticket(ticket_team={'fixture': True}, allow_model_input=True)
        body = {'ticket_id': self.ticket_id, 'revision': 4, 'request_id': str(uuid4()),
                'question_id': 'fixture-question',
                'text': formatted['confirmed']['formatted_clarification_text']}
        self.assertEqual(self.request(self.prefix + 'submit', body)[0], 409)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM outer_events').fetchone()[0], 2)
        body['allow_model_input'] = True
        status, result = self.request(self.prefix + 'submit', body)
        self.assertEqual(status, 200, result)
        with self.store.connect() as db:
            event = db.execute('SELECT body, result FROM outer_events WHERE source_event_id=?',
                               (body['request_id'],)).fetchone()
        self.assertIs(json.loads(event['body'])['allow_model_input'], True)
        self.assertEqual(json.loads(event['result'])['binding'], {'revision': 4, 'question_id': 'fixture-question'})

    def test_http_preview_cannot_activate_cli_or_sdk(self):
        from superagent.agy_sdk.agents import SuperAgentOrchestrator

        plan = SuperAgentOrchestrator.plan_ticket

        async def verify_local(agent, **options):
            self.assertIs(options['use_live_sdk'], False)
            self.assertIs(options['allow_model_input'], False)
            self.assertEqual(options['backend'], 'deterministic')
            return await plan(agent, **options)

        with patch('superagent.agy_sdk.find_agy_executable', return_value=Path('/opt/fixture/agy')), patch(
            'superagent.agy_sdk.cli_backend.AgyCliBackend.invoke_structured',
            side_effect=AssertionError('preview called the CLI'),
        ) as cli, patch.object(SuperAgentOrchestrator, 'plan_ticket', verify_local):
            self.assertEqual(self.generate()[0], 200)
            self.assertEqual(self.generate(backend='agy_cli', allow_model_input=True)[0], 400)
        cli.assert_not_called()

    def test_packaged_canary_proves_forwarded_browser_session(self):
        key = 'a' * 64
        with TemporaryDirectory() as scratch:
            app = Path(scratch) / 'app'
            backend(app)
            self.assertTrue((app / 'superagent/agy_sdk/agents.py').is_file())
            self.assertTrue((app / 'superagent/agy_sdk/cli_backend.py').is_file())
            self.assertTrue((app / 'outer_decision_http.py').is_file())
            spec = spec_from_file_location('signed_board_server', app / 'server.py')
            module = module_from_spec(spec)
            spec.loader.exec_module(module)

        class SyntheticHTTPConnection:
            def __init__(self, host, port, timeout):
                self.host, self.port = host, port

            def request(inner, method, route, body, headers):
                body = body or b''
                request_headers = {'Host': f'{inner.host}:{inner.port}', **headers}
                if body:
                    request_headers['Content-Length'] = str(len(body))
                wire_headers = ''.join(f'{name}: {value}\r\n' for name, value in request_headers.items())
                request = f'{method} {route} HTTP/1.0\r\n{wire_headers}\r\n'.encode() + body
                connection = SyntheticConnection(request)
                module.Handler(connection, ('127.0.0.1', 34567), self.server)
                inner.wire_response = SyntheticConnection(connection.response.getvalue())

            def getresponse(inner):
                response = HTTPResponse(inner.wire_response)
                response.begin()
                return response

            def close(inner):
                pass

        gateway = OuterCanary.__new__(OuterCanary)
        gateway.port = self.server.server_port
        gateway.origin = f'http://127.0.0.1:{gateway.port}'
        gateway.secret = key

        def post(name, payload):
            route = '/api/outer-canary/' + name
            handler = SimpleNamespace(path=route, json_response=lambda body, status: (status, body),
                                      respond=lambda body, _mime, status, _headers: (status, json.loads(body)))
            return gateway.post(handler, route, payload)

        with patch.dict(os.environ, {'AUTOLOOP_CANARY_GATEWAY_KEY': key}), \
                patch.dict(sys.modules, {'outer_canary': formal_outer_canary}), \
                patch.object(formal_outer_canary, 'HTTPConnection', SyntheticHTTPConnection), \
                patch.object(module.Handler, 'log_request'):
            status, generated = post('decision_board', self.generation)
            self.assertEqual(status, 200, generated)
            answer = {'board_id': generated['board']['board_id'], 'use_all_recommended': True}
            status, _ = post('decision_board_submit', {**answer, 'board_session': self.second_browser})
            self.assertEqual(status, 404)
            status, result = post('decision_board_submit', {**answer, 'board_session': self.first_browser})
            self.assertEqual(status, 200, result)
            self.assertEqual(result['confirmed']['ticket_id'], self.ticket_id)

    def test_capacity_evicts_old_board_without_exceeding_limit(self):
        with patch.object(DecisionBoards, 'max_boards', 2):
            first = self.generate()[1]['board']
            self.generate(board_session=self.second_browser)
            self.generate(board_session='3' * 32)
            self.assertEqual(len(self.server._decision_boards.records), 2)
        self.assertEqual(self.confirm(first)[0], 404)

    def test_expired_board_cannot_be_used(self):
        with patch.object(DecisionBoards, 'ttl_seconds', -1):
            board = self.generate()[1]['board']
        self.assertEqual(self.confirm(board)[0], 404)

    def agy_pilot_request(self, mode='contrast'):
        return self.prefix + 'agy-pilot-run', {
            'ticket_id': self.ticket_id,
            'revision': 4,
            'mode': mode,
            'allow_model_input': True,
            'confirm_live_antigravity': True,
        }

    def test_agy_pilot_run_is_disabled_by_default_and_enforces_dual_consent(self):
        route, payload = self.agy_pilot_request()
        # 默认未开启 --agy-live-pilot 时必须返回 404
        self.assertEqual(self.request(route, payload)[0], 404)

        # 即使误开标志，8765 正式端口也必须拒绝
        self.server.workbench.agy_live_pilot = True
        old_port = self.server.server_port
        try:
            self.server.server_port = 8765
            wire = SyntheticConnection(
                f'POST {route} HTTP/1.0\r\nHost: 127.0.0.1:8765\r\n'
                f'Cookie: odyssey_session_8765=fixture-session\r\n'
                f'Origin: http://127.0.0.1:8765\r\nX-Odyssey-CSRF: fixture-csrf\r\n'
                f'Content-Type: application/json\r\nContent-Length: {len(json.dumps(payload))}\r\n\r\n'
                f'{json.dumps(payload)}'.encode()
            )
            with patch.object(Handler, 'log_request'):
                Handler(wire, ('127.0.0.1', 34567), self.server)
            status_8765 = int(wire.response.getvalue().split(b'\r\n\r\n', 1)[0].split()[1])
            self.assertEqual(status_8765, 404)
        finally:
            self.server.server_port = old_port

        # 隔离端口上严格校对双钥匙布尔授权、查询参数、非本人与盲评工单
        self.assertEqual(self.request(route, payload, session=False)[0], 403)
        self.assertEqual(self.request(route, payload, peer='192.0.2.1')[0], 403)
        with patch.object(self.server, 'server_address', ('0.0.0.0', 18000)):
            self.assertEqual(self.request(route, payload)[0], 403)
        self.assertEqual(self.request(route, payload, csrf='wrong')[0], 403)
        self.assertEqual(self.request(route + '?extra=1', payload)[0], 400)
        duplicate = json.dumps(payload).encode()[:-1] + b', "confirm_live_antigravity": true}'
        self.assertEqual(self.request(route, duplicate)[0], 400)
        self.assertEqual(self.request(route, {**payload, 'allow_model_input': False})[0], 400)
        self.assertEqual(self.request(route, {**payload, 'allow_model_input': 1})[0], 400)
        self.assertEqual(self.request(route, {**payload, 'confirm_live_antigravity': False})[0], 400)
        self.assertEqual(self.request(route, {**payload, 'confirm_live_antigravity': 1})[0], 400)
        self.assertEqual(self.request(route, {**payload, 'mode': 'unknown'})[0], 400)
        self.assertEqual(self.request(route, {**payload, 'ticket_id': self.other_ticket})[0], 404)

        # 使用合成替身核对正式端口和隔离端口均被阻止，并返回结构化对比结果
        from superagent.agy_sdk.schemas import ContrastOption, SpecContrastSlice

        fake_slice = SpecContrastSlice(
            slice_id='contrast-fixture',
            topic='核心实现架构与演进路线',
            converged=False,
            needs_human_decision=True,
            recommended_option_id='opt-builder',
            arbitration_reason='合成对比结果',
            core_diffs=['差异 1'],
            merged_guardrails=[],
            options=[ContrastOption('opt-builder', 'builder', '方案 A', '最小改动', '取舍', '风险')],
            wall_clock_ms=10,
            serial_equivalent_ms=18,
        )
        seen_cli = {}

        async def fake_contrast(topic, ctx, *, backend, cli_backend, allow_model_input, timeout_seconds):
            seen_cli['backend'] = backend
            seen_cli['allow_model_input'] = allow_model_input
            seen_cli['live_boundary_approved'] = cli_backend.live_boundary_approved
            seen_cli['blocked_ports'] = cli_backend.blocked_ports
            return fake_slice

        # 先确保编排模块已完成顶层导入，再局部打桩 spec_contrast，避免导入期绑定到桩对象
        import superagent.agy_sdk.agents  # noqa: F401
        import superagent.agy_sdk.spec_contrast as spec_contrast_mod

        with patch.object(spec_contrast_mod, 'run_parallel_spec_contrast', side_effect=fake_contrast):
            status, body = self.request(route, payload)
        self.assertEqual(status, 200, body)
        self.assertTrue(body['ok'])
        self.assertEqual(body['blocked_ports'], list(seen_cli['blocked_ports']))
        self.assertEqual(seen_cli['backend'], 'agy_cli')
        self.assertIs(seen_cli['allow_model_input'], True)
        self.assertIs(seen_cli['live_boundary_approved'], True)
        self.assertTrue({8765, 18000} <= set(seen_cli['blocked_ports']))

        # 试验操作员（非本人会话）不得触发在线 Antigravity 试单
        self.server.trial_operator_token = 'trial-secret'
        trial_wire = SyntheticConnection(
            f'POST {route} HTTP/1.0\r\nHost: 127.0.0.1:18000\r\n'
            f'Cookie: odyssey_session_18000=fixture-session\r\n'
            f'Origin: http://127.0.0.1:18000\r\nX-Odyssey-CSRF: fixture-csrf\r\n'
            f'X-Odyssey-Trial-Operator: trial-secret\r\n'
            f'Content-Type: application/json\r\nContent-Length: {len(json.dumps(payload))}\r\n\r\n'
            f'{json.dumps(payload)}'.encode()
        )
        with patch.object(Handler, 'log_request'):
            Handler(trial_wire, ('127.0.0.1', 34567), self.server)
        self.assertEqual(int(trial_wire.response.getvalue().split(b'\r\n\r\n', 1)[0].split()[1]), 403)
        self.server.trial_operator_token = ''

        # 未完成原话授权的工单严禁走在线对比
        self.update_ticket(needs_model_consent=True)
        self.assertEqual(self.request(route, payload)[0], 409)
        self.update_ticket(needs_model_consent=False)

        # 盲评工单严禁走在线对比
        self.update_ticket(acceptance_contract={'criteria': [{'verifier_id': 'blind-projection', 'required': True}]})
        self.assertEqual(self.request(route, payload)[0], 409)


    def test_agy_pilot_startup_requires_distinct_canonical_scratch_directories(self):
        class ReachedBind(Exception):
            pass

        with TemporaryDirectory(dir='/private/tmp') as scratch:
            base = Path(scratch)
            runtime, hub = base / 'runtime', base / 'hub'
            linked = base / 'outside'
            linked.symlink_to(Path('/usr'))
            options = ['--agy-live-pilot', '--outer-intelligence', '--goal-pilot']

            def attempt(port, runtime_path, hub_path):
                argv = [str(BOARD / 'server.py'), *options, '--port', str(port),
                        '--runtime', str(runtime_path), '--hub-home', str(hub_path)]
                with patch.object(sys, 'argv', argv):
                    runpy.run_path(argv[0], run_name='__main__')

            with patch('http.server.ThreadingHTTPServer', side_effect=ReachedBind) as bind:
                with self.assertRaises(ReachedBind):
                    attempt(18000, runtime, hub)
                self.assertEqual(bind.call_args.args[0], ('127.0.0.1', 18000))
                bind.reset_mock()
                for port, rt, hh in (
                    (8765, runtime, hub), (18000, linked, hub), (18000, runtime, runtime),
                    (18000, runtime, runtime / 'hub'), (18000, runtime, Path('/private/tmp')),
                ):
                    with self.subTest(port=port, runtime=rt, hub=hh), patch('sys.stderr', new=io.StringIO()):
                        with self.assertRaises(SystemExit) as raised:
                            attempt(port, rt, hh)
                        self.assertEqual(raised.exception.code, 2)
                bind.assert_not_called()

    def test_agy_pilot_rechecks_authorization_and_serializes_requests(self):
        route, payload = self.agy_pilot_request()
        self.server.workbench.agy_live_pilot = True
        start, release = threading.Event(), threading.Event()

        async def pending_contrast(*_args, **_kwargs):
            start.set()
            if not release.wait(timeout=3):
                raise AssertionError('试单未释放')
            return None  # 工单变化应先于模型结果序列化。

        with patch('superagent.agy_sdk.spec_contrast.run_parallel_spec_contrast',
                   new=AsyncMock(side_effect=pending_contrast)) as contrast:
            with ThreadPoolExecutor() as pool:
                first = pool.submit(self.request, route, payload)
                try:
                    self.assertTrue(start.wait(timeout=3))
                    self.assertEqual(self.request(route, payload)[0], 409)
                    self.update_ticket(needs_model_consent=True)
                finally:
                    release.set()
                self.assertEqual(first.result(timeout=3)[0], 409)
            self.assertEqual(self.request(route, payload)[0], 409)
            self.assertEqual(contrast.await_count, 1)

    def test_agy_pilot_provider_refusal_is_503_for_both_modes(self):
        from superagent.agy_sdk.cli_backend import AgyCliBackend

        self.server.workbench.agy_live_pilot = True
        with patch.object(AgyCliBackend, 'executable', new_callable=PropertyMock,
                          side_effect=AssertionError('隔离闸门须在查找 CLI 之前关闭')) as executable:
            for mode in ('contrast', 'four_agents'):
                route, payload = self.agy_pilot_request(mode)
                status, result = self.request(route, payload)
                self.assertEqual(status, 503, result)
                self.assertIn('隔离', result['error'])
            executable.assert_not_called()

    def test_agy_pilot_four_roles_cannot_self_certify_planned_files(self):
        from superagent.agy_sdk.cli_backend import AgyCliBackend
        from superagent.agy_sdk.schemas import ShadowVerifyReport

        route, payload = self.agy_pilot_request('four_agents')
        self.server.workbench.agy_live_pilot = True
        response = SimpleNamespace(to_dict=lambda: {'fixture': True}, structured_output={})

        async def plan(pkg, *_args, **_kwargs):
            return {'artifacts_planned': [pkg.write_paths[0]], 'l2_blocker': ''}

        with patch.object(AgyCliBackend, 'run_super_router_triage', return_value=response), \
                patch.object(AgyCliBackend, 'run_worker_package', side_effect=plan), \
                patch.object(AgyCliBackend, 'run_shadow_prewarm', return_value=['合成检查']), \
                patch.object(AgyCliBackend, 'run_shadow_verify', return_value=ShadowVerifyReport(
                    passed=True, evidence_summary='模型同意计划文件。')) as verify, \
                patch.object(AgyCliBackend, 'run_steward_triage', return_value=response):
            status, result = self.request(route, payload)
        self.assertEqual(status, 200, result)
        verify.assert_awaited_once()
        orchestration = result['orchestration']
        self.assertTrue(orchestration['package_results'])
        self.assertFalse(orchestration['shadow_report']['passed'])
        self.assertIn('缺少宿主', orchestration['shadow_report']['evidence_summary'])
        self.assertEqual(orchestration['status'], 'needs_fast_repair')


if __name__ == '__main__':
    unittest.main()
