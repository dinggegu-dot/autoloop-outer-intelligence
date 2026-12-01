"""回归测试：小错快修分类器、Antigravity 沙箱受控验证、30 天统计、实时进度、只读参考与飞书结构化澄清。"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(REPO / '飞书工作入口') not in sys.path:
    sys.path.insert(0, str(REPO / '飞书工作入口'))

import outer_channels
from superagent.goal_antigravity import _verify_seatbelt, run_sandboxed_verifications
from superagent.goal_engine import GoalEngine
from superagent.goal_team_records import public_live_activity
from superagent.goal_team_repair import classify_local_fast_repair
from superagent.local_references import inspect_local_path, validate_templates
from superagent.team_profiles import ANTIGRAVITY, CODEX, SANDBOX_VERIFICATION_VERSION, new_team_profile, role_capabilities
from superagent.team_stats import compute_team_stats
from workbench import Problem, Store


class LocalFastRepairTest(TestCase):
    def _sample(self, *, step=0, elapsed=30, budget=600, repairs=0, digest='a' * 64):
        contract = {
            'criteria': [
                {'criterion_id': 'c1', 'required': True, 'verification_type': 'DETERMINISTIC', 'verifier_id': 'json-artifact',
                 'test_spec': {'path': 'a.json'}},
                {'criterion_id': 'c2', 'required': True, 'verification_type': 'DETERMINISTIC', 'verifier_id': 'json-artifact',
                 'test_spec': {'path': 'b.json'}},
            ],
        }
        task = {
            'workflow': 'goal',
            'step': step,
            'phase': 'review',
            'elapsed_seconds': elapsed,
            'plan': {'steps': [
                {'objective': 'step 0', 'acceptance': ['c1']},
                {'objective': 'step 1', 'acceptance': ['c2']},
            ]},
            'goal_execution': {
                'enabled': True,
                'stage': 'review',
                'repairs': repairs,
                'decisions': [],
                'checkpoint': {'digest': digest, 'files': {'a.json': '1' * 64, 'b.json': '2' * 64}},
                'outer': {'mandate': {'budget_seconds': budget}, 'acceptance_contract': contract},
            },
        }
        assignment = {'id': 'assign-1', 'version': 1, 'step': step}
        return task, assignment, contract

    def test_local_deterministic_failure_qualifies_and_protects_passing_files(self):
        task, assignment, contract = self._sample()
        task['plan']['steps'][0]['acceptance'] = ['c1', 'c2']
        rows = [
            {'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'expected ok=true'},
            {'id': 'c2', 'status': 'PASS', 'passed': True, 'detail': 'ok'},
        ]
        verdict = classify_local_fast_repair(task, assignment, rows, contract)
        self.assertTrue(verdict['eligible'])
        self.assertEqual(verdict['phase'], 'repair')
        self.assertEqual(verdict['attempt'], 1)
        self.assertEqual(verdict['retained'], [{'path': 'b.json', 'sha256': '2' * 64}])

        # 接入 GoalEngine._try_local_fast_repair：第 1 次成功快修
        self.assertTrue(GoalEngine._try_local_fast_repair(task, assignment, rows, contract))
        self.assertEqual(task['goal_execution']['stage'], 'repair')
        self.assertEqual(task['goal_execution']['decisions'][-1]['kind'], 'local_fast_repair')
        self.assertEqual(task['goal_execution']['repairs'], 1)

        # 同版本同错误不原地打转，直接升格外层协调
        task['goal_execution']['checkpoint']['digest'] = 'b' * 64
        self.assertFalse(GoalEngine._try_local_fast_repair(task, assignment, rows, contract))
        self.assertEqual(task['goal_execution']['decisions'][-1]['kind'], 'local_fast_repair_escalated')
        self.assertEqual(task['goal_execution']['decisions'][-1]['reason'], 'repeated_failure')

        # 换了新产物仍有不同局部失败时，允许第 2 次快修；第 3 次超额升格
        rows2 = [{'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'missing field x'}, rows[1]]
        self.assertTrue(GoalEngine._try_local_fast_repair(task, assignment, rows2, contract))
        self.assertEqual(task['goal_execution']['repairs'], 2)
        task['goal_execution']['checkpoint']['digest'] = 'c' * 64
        rows3 = [{'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'wrong type'}, rows[1]]
        self.assertFalse(GoalEngine._try_local_fast_repair(task, assignment, rows3, contract))
        self.assertEqual(task['goal_execution']['decisions'][-1]['reason'], 'repair_limit_reached')

    def test_cross_stage_low_budget_scope_and_mixed_failures_escalate(self):
        # 跨阶段回归（当前 step=1，但 step=0 的 c1 失败）
        task, assignment, contract = self._sample(step=1)
        rows = [{'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'regressed'}]
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract)['reason'], 'cross_stage_failure')

        # 预算不足
        task, assignment, contract = self._sample(elapsed=580, budget=600)
        rows = [{'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'bad json'}]
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract)['reason'], 'budget_low')

        # 范围/禁止操作冲突
        task, assignment, contract = self._sample()
        rows = [{'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': '触发禁止操作：write outside workspace'}]
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract)['reason'], 'scope_conflict')

        # FAIL 与 ERROR 混合
        task, assignment, contract = self._sample()
        task['plan']['steps'][0]['acceptance'] = ['c1', 'c2']
        rows = [
            {'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'mismatch'},
            {'id': 'c2', 'status': 'ERROR', 'passed': False, 'detail': 'runner error'},
        ]
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract)['reason'], 'mixed_or_inconclusive')

    def test_fast_repair_checks_dispatch_budget_and_keeps_existing_retention(self):
        task, assignment, contract = self._sample(elapsed=540, budget=600)
        rows = [{'id': 'c1', 'status': 'FAIL', 'passed': False, 'detail': 'bad json'}]
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract,
                         review_seconds=50, repair_seconds=12)['reason'], 'budget_low')
        task.update(calls=3, max_calls=4)
        self.assertFalse(GoalEngine._try_local_fast_repair(task, assignment, rows, contract))
        self.assertEqual(task['goal_execution']['decisions'][-1]['reason'], 'budget_low')

        prior = {'path': 'frozen.txt', 'sha256': 'c' * 64}
        state = task['goal_execution']
        state['checkpoint']['files']['frozen.txt'] = prior['sha256']
        state['coordination_retention'] = [prior]
        task['max_calls'] = 10
        self.assertTrue(GoalEngine._try_local_fast_repair(task, assignment, rows, contract))
        self.assertIn(prior, state['coordination_retention'])
        self.assertFalse(GoalEngine._try_local_fast_repair(task, assignment,
                         [{'id': 'c2', 'status': 'FAIL', 'passed': False, 'detail': 'regressed'}], contract))

        task, assignment, contract = self._sample()
        task['goal_execution']['coordination_retention'] = [{'path':'A.json', 'sha256':'1' * 64}]
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract)['reason'], 'scope_conflict')
        task['goal_execution']['coordination_retention'] = []
        contract['criteria'][0]['verification_type'] = 'MODEL_REVIEW'
        self.assertEqual(classify_local_fast_repair(task, assignment, rows, contract)['reason'], 'non_deterministic_failure')


class AntigravitySandboxVerifyTest(TestCase):
    def test_role_capabilities_and_sandboxed_verifiers(self):
        profile = new_team_profile()
        self.assertTrue(role_capabilities(profile, 'implementer')['shell'])
        mixed = dict(profile, version=SANDBOX_VERIFICATION_VERSION,
                     role_runtimes={'implementer': ANTIGRAVITY, 'advisor': ANTIGRAVITY, 'reviewer': ANTIGRAVITY})
        self.assertTrue(role_capabilities(mixed, 'implementer')['sandbox_verify'])
        self.assertFalse(role_capabilities(mixed, 'implementer')['shell'])
        self.assertFalse(role_capabilities(mixed, 'advisor')['sandbox_verify'])
        self.assertTrue(role_capabilities(mixed, 'reviewer')['sandbox_verify'])

        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / 'good.json').write_text('{"ok": true}', encoding='utf-8')
            (root / 'bad.json').write_text('{invalid', encoding='utf-8')
            (root / 'app.py').write_text('def add(a, b):\n    return a + b\n', encoding='utf-8')
            (root / 'broken.py').write_text('def broken(:\n', encoding='utf-8')

            receipts = run_sandboxed_verifications(root, [
                {'kind': 'json_parse', 'target': 'good.json'},
                {'kind': 'json_parse', 'target': 'bad.json'},
                {'kind': 'python_syntax', 'target': 'app.py'},
                {'kind': 'python_syntax', 'target': 'broken.py'},
            ], use_seatbelt=False)
            self.assertEqual([r['status'] for r in receipts], ['completed', 'failed', 'completed', 'failed'])
            self.assertTrue(all(r['name'] == 'antigravity_sandbox_verify' and r['settled'] for r in receipts))

            for req in ([{'kind':'python_unittest', 'target':'app.py'}],
                        [{'kind':'node_syntax', 'target':'test.mjs'}]):
                (root / 'test.mjs').write_text('export {};')
                receipt, = run_sandboxed_verifications(root, req, use_seatbelt=False)
                self.assertEqual(receipt['exit_code'], -1)
                self.assertIn('未启动', receipt['stderr'])

            for bad_req in (
                [{'kind': 'shell', 'target': 'app.py'}],
                [{'kind': 'json_parse', 'target': '../outside.json'}],
                [{'kind': 'python_syntax', 'target': 'good.json'}],
                [{'kind': 'json_parse', 'target': 'good.json'}] * 7,
            ):
                with self.subTest(bad_req=bad_req), self.assertRaises(ValueError):
                    run_sandboxed_verifications(root, bad_req, use_seatbelt=False)

            (root / 'link.json').symlink_to(root / 'good.json')
            with self.assertRaises(ValueError):
                run_sandboxed_verifications(root, [{'kind':'json_parse', 'target':'link.json'}])

            policy = _verify_seatbelt(root, '/usr/bin/python3')
            self.assertIn('(deny network*)', policy)
            self.assertIn('(deny file-write*)', policy)
            self.assertIn('(deny default)', policy)
            self.assertNotIn('(allow file-write*', policy)


class TeamStatsAndLiveActivityTest(TestCase):
    def test_compute_team_stats_aggregates_and_protects_unsealed_blind(self):
        with TemporaryDirectory() as temp:
            store = Store(Path(temp))
            now_iso = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
            old_iso = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat(timespec='milliseconds')

            def insert_task(tid, body, updated=now_iso):
                with store.connect() as db:
                    db.execute('INSERT INTO tasks(id,request_id,body,updated_at) VALUES(?,?,?,?)',
                               (tid, f'req-{tid}', json.dumps(body, ensure_ascii=False), updated))

            # 1) 一次通过的团队工单
            insert_task('wb-' + '1' * 32, {
                'id': 'wb-' + '1' * 32, 'status': 'completed', 'elapsed_seconds': 120, 'updated_at': now_iso,
                'goal_execution': {
                    'repairs': 0, 'decisions': [], 'artifact_reviews': [{'state': 'accepted'}],
                    'outer': {'mandate': {'execution_profile': new_team_profile()}},
                    'assignments': [{'id': 'a1', 'phase': 'execute', 'role_calls': [
                        {'role': 'lead', 'runtime': CODEX, 'model': 'gpt-6.2-sol', 'status': 'completed',
                         'started_ns': 1_000_000_000, 'ended_ns': 3_000_000_000, 'usage': {'total_tokens': 1500}},
                        {'role': 'implementer', 'runtime': CODEX, 'model': 'gpt-6.2-sol', 'status': 'completed',
                         'started_ns': 3_000_000_000, 'ended_ns': 6_000_000_000, 'usage': {'total_tokens': 2500}},
                    ]}],
                },
            })
            # 2) 经过 1 次小错快修后完成的团队工单
            insert_task('wb-' + '2' * 32, {
                'id': 'wb-' + '2' * 32, 'status': 'completed', 'elapsed_seconds': 240, 'updated_at': now_iso,
                'goal_execution': {
                    'repairs': 1, 'decisions': [{'kind': 'local_fast_repair'}],
                    'outer': {'mandate': {'execution_profile': new_team_profile()}},
                    'assignments': [{'id': 'a2', 'phase': 'repair', 'role_calls': [
                        {'role': 'implementer', 'runtime': CODEX, 'model': 'gpt-6.2-sol', 'status': 'completed',
                         'usage': {'total_tokens': 1000}},
                    ]}],
                },
            })
            # 3) 未解锁盲评工单（必须被排除，绝不泄露模型组合）
            insert_task('wb-' + '3' * 32, {
                'id': 'wb-' + '3' * 32, 'status': 'awaiting_artifact_review', 'elapsed_seconds': 90, 'updated_at': now_iso,
                'goal_execution': {
                    'outer': {
                        'acceptance_contract': {'criteria': [{'required': True, 'verifier_id': 'blind-projection'}]},
                        'mandate': {'execution_profile': dict(new_team_profile(), role_runtimes={'lead': ANTIGRAVITY})},
                    },
                    'assignments': [],
                },
            })
            # 4) 超过 30 天窗口的历史工单（应被排除）
            insert_task('wb-' + '4' * 32, {
                'id': 'wb-' + '4' * 32, 'status': 'completed', 'elapsed_seconds': 500, 'updated_at': old_iso,
                'goal_execution': {'outer': {'mandate': {'execution_profile': new_team_profile()}}, 'assignments': []},
            }, updated=old_iso)

            stats = compute_team_stats(store, days=30)
            self.assertEqual(stats['summary']['total_tickets'], 2)
            self.assertEqual(stats['summary']['completed_tickets'], 2)
            self.assertEqual(stats['summary']['first_pass_tickets'], 1)
            self.assertEqual(stats['summary']['first_pass_rate'], 0.5)
            self.assertEqual(stats['summary']['avg_elapsed_seconds'], 180.0)
            self.assertEqual(stats['summary']['total_tokens'], 5000)
            self.assertEqual(stats['summary']['local_fast_repairs_saved'], 1)
            self.assertEqual(len(stats['combos']), 1)

    def test_public_live_activity_reports_running_role_and_redacts_blind(self):
        now_iso = datetime.now(timezone.utc).isoformat(timespec='milliseconds')
        task = {
            'status': 'executing', 'elapsed_seconds': 42, 'updated_at': now_iso,
            'goal_execution': {
                'stage': 'execute',
                'outer': {'mandate': {'execution_profile': new_team_profile()}, 'acceptance_contract': {'criteria': []}},
                'assignments': [{
                    'id': 'a1', 'phase': 'execute', 'state': 'dispatched',
                    'role_calls': [
                        {'role': 'lead', 'runtime': CODEX, 'model': 'gpt-6.2-sol', 'status': 'completed',
                         'summary': '完成拆解', 'verify': ['已核对边界']},
                        {'role': 'implementer', 'runtime': CODEX, 'model': 'gpt-6.2-sol', 'effort': 'high',
                         'status': 'reserved', 'reserved_at': now_iso},
                    ],
                }],
                'decisions': [{'kind': 'local_fast_repair'}],
            },
        }
        live = public_live_activity(task)
        self.assertTrue(live['active'])
        self.assertEqual(live['role'], 'implementer')
        self.assertEqual(live['role_label'], '执行者')
        self.assertEqual(live['model'], 'gpt-6.2-sol')
        self.assertEqual(live['completed_roles'], 1)
        self.assertEqual(live['local_fast_repairs'], 1)
        self.assertIn('已核对边界', live['latest_check']['label'])

        # 盲评工单隐藏模型和运行器
        task['goal_execution']['outer']['acceptance_contract']['criteria'] = [
            {'required': True, 'verifier_id': 'blind-projection'},
        ]
        blind_live = public_live_activity(task)
        self.assertTrue(blind_live['blind_redacted'])
        self.assertIsNone(blind_live['model'])
        self.assertIsNone(blind_live['completed_roles'])


class LocalReferencesAndFeishuClarificationTest(TestCase):
    def test_inspect_local_path_filters_sensitive_files_and_keeps_readonly(self):
        with TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            docs = home / 'notes'
            docs.mkdir()
            (docs / 'spec.md').write_text('# 需求说明\n内容完整。', encoding='utf-8')
            (docs / '.env').write_text('API_KEY=secret', encoding='utf-8')
            (docs / 'private.key').write_text('synthetic-key-fixture', encoding='utf-8')
            (docs / 'data.sqlite3').write_bytes(b'synthetic-db-fixture\x00')
            (docs / 'link.md').symlink_to(docs / 'spec.md')

            result = inspect_local_path(str(docs), home=home)
            self.assertTrue(result['read_only'])
            self.assertEqual([f['name'] for f in result['files']], ['spec.md'])
            skipped_names = {item['name'] for item in result['skipped']}
            self.assertTrue({'.env', 'private.key', 'data.sqlite3', 'link.md'} <= skipped_names)

            with self.assertRaises(Problem):
                inspect_local_path(str(docs / '.env'), home=home)
            with self.assertRaises(Problem):
                inspect_local_path(str(docs / 'link.md'), home=home)
            with self.assertRaises(Problem):
                inspect_local_path('/etc/hosts', home=home)

    def test_validate_templates(self):
        ok = validate_templates([{'id': 'tpl-1', 'name': '周报', 'goal': '输出周报', 'acceptance': '结构清晰', 'team_review_mode': 'review'}])
        self.assertEqual(len(ok), 1)
        with self.assertRaises(Problem):
            validate_templates([{'id': 'bad id!', 'name': '周报', 'goal': 'x'}])
        with self.assertRaises(Problem):
            validate_templates([{'id': 'tpl-1', 'name': '周报', 'goal': 'x', 'extra': 1}])

    def test_feishu_structured_clarification_card_and_click_response(self):
        import outer_bridge

        draft = {
            'id': 'wb-' + 'a' * 32, 'status': 'AWAITING_CLARIFICATION',
            'revision': 3, 'goal_revision': 1, 'acceptance_revision': 0,
            'summary': '导出报表格式',
            'question': {
                'question_id': 'q-' + 'b' * 32,
                'question_text': '请问希望导出哪种格式？',
                'reason': '不同格式验收器不同',
                'options': ['Markdown 文档（推荐）：适合直接阅读和编辑', 'CSV 表格：适合 Excel 导入'],
            },
        }
        card = outer_channels.card(draft)
        action_keys = [key for key, _label in card['actions']]
        self.assertIn('outer_clarify_0', action_keys)
        self.assertIn('outer_clarify_1', action_keys)
        self.assertEqual(card['binding']['question_id'], 'q-' + 'b' * 32)
        self.assertEqual(len(card['binding']['clarification_options']), 2)

        calls = []

        class FakeBoard:
            def call(self, endpoint, *, command, payload):
                calls.append((endpoint, command, payload))
                return {'ok': True}

        class FakeBridge:
            board = FakeBoard()

        reply = outer_bridge.respond(FakeBridge(), {
            'message_id': 'msg-1', 'message_type': 'wb_click',
            'action': 'outer_clarify_0', 'reply_to': 'om_card_1', 'content': '',
        }, card)
        self.assertIn('已接收', reply)
        submit_call = next(item for item in calls if item[1] == 'submit')
        self.assertEqual(submit_call[2]['question_id'], 'q-' + 'b' * 32)
        self.assertEqual(submit_call[2]['revision'], 3)
        self.assertIn('Markdown 文档', submit_call[2]['text'])
