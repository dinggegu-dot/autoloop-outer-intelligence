"""WP2 单元测试：外层三角色去 Codex 绑定（纯 AGY 零 Codex 接单/验收/协调）+ 大仓库 Git Worktree 变更集清单。"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from workbench import Problem, Store, Workbench
from outer_workbench import create_task
from superagent import team_profiles as profiles
from superagent.drivers.base import AGY_RUNTIME, CODEX_RUNTIME, DETERMINISTIC_RUNTIME
from superagent.goal_runtime import manifest
from superagent.outer_model import (
    SCOPED_PROMPT_VERSION,
    TEAM_INTAKE_SCHEMA,
    UnifiedOuterModel,
    UnifiedTicketTeamModel,
    role_invoke,
)
from superagent.outer_verification import SCOPED_COORDINATOR, SCOPED_COORDINATOR_TOOLS, coordination_schema
from superagent.worktree_manager import (
    create_isolated_worktree,
    git_changeset_manifest,
    git_head_sha,
    is_git_repo,
    remove_isolated_worktree,
)


def _pure_agy_selections():
    return {
        'intake': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-neon', 'effort': 'medium'},
        'acceptance': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-carbon', 'effort': 'high'},
        'coordinator': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-hydrogen', 'effort': 'high'},
        'lead': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-carbon', 'effort': 'medium'},
        'advisor': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-hydrogen', 'effort': 'high'},
        'design_advisor': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-hydrogen', 'effort': 'high'},
        'implementer': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-carbon', 'effort': 'high'},
        'reviewer': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-neon', 'effort': 'high'},
        'steward': {'runtime': DETERMINISTIC_RUNTIME, 'model': 'local-rules', 'effort': 'auto'},
    }


def _fake_agy_models():
    return {
        'gemini-4-neon': {'low': 'gemini-4-neon-low', 'medium': 'gemini-4-neon-medium', 'high': 'gemini-4-neon-high'},
        'gemini-4-carbon': {'medium': 'gemini-4-carbon-medium', 'high': 'gemini-4-carbon-high'},
        'gemini-4-hydrogen': {'high': 'gemini-4-hydrogen-high'},
    }


class Wp2OuterParityAndWorktreeTest(TestCase):
    def test_pure_antigravity_ticket_requires_only_google_consent_and_calls_zero_codex(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store = Store(root / 'state')
            wb = Workbench(store, goal_team=True, outer_enabled=True, outer_workbench_entry=True)
            wb.outer_goal_team = True
            with patch('superagent.goal_antigravity.executable', return_value='/trusted/agy'), patch(
                    'superagent.goal_antigravity.available_models', return_value=_fake_agy_models()):
                # 缺 Google 授权被拒绝
                with self.assertRaises(Problem):
                    create_task(wb, {
                        'workflow': 'outer',
                        'name': '纯 AGY 合成单',
                        'goal': '输出 hello.txt',
                        'request_id': str(uuid4()),
                        'team_roles': _pure_agy_selections(),
                    })
                # 仅勾选 allow_antigravity_input（无需勾选 Codex allow_model_input）即可建单！
                req_id = str(uuid4())
                created = create_task(wb, {
                    'workflow': 'outer',
                    'name': '纯 AGY 合成单',
                    'goal': '输出 hello.txt',
                    'request_id': req_id,
                    'team_roles': _pure_agy_selections(),
                    'allow_antigravity_input': True,
                })
                self.assertEqual(created['workflow'], 'outer')
                ticket_id = created['ticket_id']

                # 混搭单只勾 Google 不勾 Codex 必须被拒绝
                mixed = dict(_pure_agy_selections(), reviewer={'runtime': CODEX_RUNTIME, 'model': 'gpt-6.2-sol', 'effort': 'high'})
                with self.assertRaises(Problem):
                    create_task(wb, {
                        'workflow': 'outer',
                        'name': '混搭单',
                        'goal': '输出 hello.txt',
                        'request_id': str(uuid4()),
                        'team_roles': mixed,
                        'allow_antigravity_input': True,
                    })

            # 验证外层 intake_assessor 走 AgyDriver，且全程 0 次调用 Codex._execute
            agy_calls = []

            def fake_agy_invoke(self_drv, req):
                agy_calls.append((req.role, req.mode, req.model, req.effort))
                return {
                    'driver': AGY_RUNTIME,
                    'model': req.model,
                    'session': '11111111-2222-4333-8444-555555555555',
                    'usage': {'input_tokens': 50, 'output_tokens': 25, 'total_tokens': 75},
                    'tools': [],
                    'result': {
                        'schema_version': 1,
                        'event_id': 'ev-1',
                        'input_snapshot_revision': 1,
                        'intent': 'create',
                        'relation_type': 'new',
                        'candidate_ticket_ids': [],
                        'relation_evidence_refs': ['ev-1'],
                        'goal_draft': {
                            'goal_statement': '输出 hello.txt',
                            'deliverables': [{'description': '输出 hello.txt', 'source': 'USER_EXPLICIT', 'source_refs': ['ev-1']}],
                            'required_capabilities': [],
                            'nonfunctional_requirements': [],
                            'constraints': [],
                            'assumptions': [],
                            'out_of_scope': [],
                            'preferences': [],
                            'design_conditions': [],
                        },
                        'assumptions': [],
                        'critical_ambiguities': [],
                        'proposed_question': {'question_text': '', 'options': [], 'reason': '', 'blocking_scope': ''},
                        'suggested_action': 'CREATE_DRAFT',
                        'reason': '目标明确',
                        'preference_support': [],
                        'question_targets': [],
                    },
                }

            adapter = UnifiedTicketTeamModel(timeout=30)
            with patch('superagent.goal_antigravity.executable', return_value='/trusted/agy'), patch(
                    'superagent.goal_antigravity.available_models', return_value=_fake_agy_models()):
                frozen = profiles.new_team_profile(_pure_agy_selections())
            ctx = {
                'ticket_id': ticket_id,
                'ticket_team': {'id': ticket_id, 'workflow_profile': 'router-team-v1'},
                'execution_profile': frozen,
                'event_id': 'ev-1',
                'relevant_thread_refs': ['ev-1'],
            }
            with patch('superagent.drivers.agy_driver.AgyDriver.invoke', fake_agy_invoke), patch.object(
                    UnifiedTicketTeamModel, '_execute', side_effect=AssertionError('纯 AGY 单禁止调用 Codex')):
                inv = role_invoke(adapter, 'intake_assessor', ctx, TEAM_INTAKE_SCHEMA)
            self.assertEqual(inv['model'], 'gemini-4-neon')
            self.assertEqual(agy_calls, [('intake_assessor', 'structured-only', 'gemini-4-neon', 'medium')])

    def test_scoped_coordinator_dispatches_to_agy_with_host_precollected_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp).resolve()
            with patch('superagent.goal_antigravity.executable', return_value='/trusted/agy'), patch(
                    'superagent.goal_antigravity.available_models', return_value=_fake_agy_models()):
                frozen = profiles.new_team_profile(_pure_agy_selections())
            coord_ctx = {
                'ticket_id': 'wb-1234',
                'goal_revision': 1,
                'acceptance_revision': 1,
                'mandate_revision': 1,
                'plan_revision': 1,
                'stage': 'step-1',
                'goal': '修测试',
                'acceptance': [],
                'scope': ['workspace'],
                'forbidden_operations': [],
                'available_actions': ['REPAIR', 'ESCALATE'],
                'evidence_refs': ['fail-key-1'],
                'retained_outputs': ['keep.py'],
                'recent_operator_notes': [],
                'last_implementation_summary': '',
                'input_snapshot_revision': '1',
                'coordinator_profile': SCOPED_COORDINATOR,
                'affected_steps': [0],
                'verification_items': ['c1'],
                'replan_affected_steps': [0],
                'replan_verification_items': ['c1'],
                'retainable_file_versions': {'keep.py': 'a' * 64},
                'execution_profile': frozen,
                'tool_evidence': {name: {'ok': True, 'ref': name} for name in SCOPED_COORDINATOR_TOOLS},
            }
            captured_prompt = {}

            def fake_agy_invoke(self_drv, req):
                captured_prompt['text'] = req.prompt
                captured_prompt['model'] = req.model
                return {
                    'driver': AGY_RUNTIME,
                    'model': req.model,
                    'session': '22222222-3333-4444-8555-666666666666',
                    'usage': {'input_tokens': 80, 'output_tokens': 30, 'total_tokens': 110},
                    'tools': [],
                    'result': {
                        'schema_version': 2,
                        'input_snapshot_revision': '1',
                        'action': 'REPAIR',
                        'reason': '局部修补',
                        'evidence_refs': ['fail-key-1'],
                        'plan_change': '',
                        'retained_outputs': ['keep.py'],
                        'scope_change': False,
                        'approval_required': False,
                        'remaining_risk': '',
                        'affected_steps': [0],
                        'retained_artifacts': [{'path': 'keep.py', 'sha256': 'a' * 64}],
                        'verification_items': ['c1'],
                    },
                }

            adapter = UnifiedOuterModel(timeout=45).with_execution(run_dir, lambda: __import__('contextlib').nullcontext())
            with patch('superagent.drivers.agy_driver.AgyDriver.invoke', fake_agy_invoke), patch.object(
                    UnifiedOuterModel, '_execute', side_effect=AssertionError('协调器切 AGY 后不应调用 Codex')):
                inv = role_invoke(adapter, 'goal_coordinator', coord_ctx, coordination_schema(coord_ctx))
            self.assertEqual(captured_prompt['model'], 'gemini-4-hydrogen')
            self.assertIn('coordination_evidence', captured_prompt['text'])
            self.assertNotIn('execution_profile', captured_prompt['text'])
            self.assertEqual(inv['prompt_version'], SCOPED_PROMPT_VERSION)
            self.assertEqual(len(inv['tools']), 4)
            self.assertEqual(inv['result']['action'], 'REPAIR')

    def test_large_git_worktree_breaks_200_file_cap_and_enforces_write_domain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / 'big_repo'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
            subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=repo, check=True)
            subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=repo, check=True)
            src = repo / 'src'
            docs = repo / 'docs'
            src.mkdir()
            docs.mkdir()
            for i in range(240):
                (src / f'm_{i:03d}.py').write_text(f'X = {i}\n', encoding='utf-8')
            (docs / 'README.md').write_text('# Big Repo\n', encoding='utf-8')
            subprocess.run(['git', 'add', '.'], cwd=repo, check=True)
            subprocess.run(['git', 'commit', '-q', '-m', 'init 241 files'], cwd=repo, check=True)

            self.assertTrue(is_git_repo(repo))
            base = git_head_sha(repo)
            wt = create_isolated_worktree(repo, root / 'wt-pkg-1', ref=base)
            try:
                (wt / 'src' / 'm_239.py').write_text('X = 999\n', encoding='utf-8')
                # goal_runtime.manifest 自动切到 git_worktree 变更集清单，不再因 >200 文件报错！
                m = manifest(wt)
                self.assertEqual(m['mode'], 'git_worktree')
                self.assertEqual(m['base_sha'], base)
                self.assertEqual(m['artifacts'], ['src/m_239.py'])

                # 写域校验：只允许 src/ 时通过；改了 docs/ 立即阻断
                scoped_ok = git_changeset_manifest(wt, base_sha=base, allowed_write_prefixes=['src'])
                self.assertEqual(scoped_ok['artifacts'], ['src/m_239.py'])
                (wt / 'docs' / 'README.md').write_text('# Unauthorized\n', encoding='utf-8')
                with self.assertRaises(Problem):
                    git_changeset_manifest(wt, base_sha=base, allowed_write_prefixes=['src'])
            finally:
                remove_isolated_worktree(repo, wt)
            self.assertFalse(wt.exists())
