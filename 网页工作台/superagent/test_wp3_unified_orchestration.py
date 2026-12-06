"""WP3 单元测试：统一双 CLI 驱动编排（平行对比、跨软件工作包 DAG、runtime-status 与管家操作）。"""
from __future__ import annotations

import asyncio
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from superagent import team_profiles as profiles
from superagent.agy_sdk.agents import SuperAgentOrchestrator
from superagent.agy_sdk.schemas import ShadowVerifyReport, WorkPackageDAG, WorkPackageNode
from superagent.agy_sdk.spec_contrast import run_parallel_spec_contrast
from superagent.drivers.base import AGY_RUNTIME, CODEX_RUNTIME, DETERMINISTIC_RUNTIME


def _fake_models():
    return {
        'gemini-4-neon': {'low': 'gemini-4-neon-low', 'medium': 'gemini-4-neon-medium'},
        'gemini-4-carbon': {'high': 'gemini-4-carbon-high'},
    }


class Wp3UnifiedOrchestrationTest(TestCase):
    def test_cross_vendor_parallel_spec_contrast_uses_unified_drivers_without_api_key(self):
        seen = []

        class FakeDriver:
            def __init__(self, rt):
                self.rt = rt

            def invoke(self, req):
                seen.append((self.rt, req.role, req.mode))
                return {
                    'driver': self.rt,
                    'model': req.model,
                    'result': {
                        'option_id': 'opt-builder' if 'builder' in req.role else 'opt-challenger',
                        'label': f'{self.rt} 路线',
                        'core_claim': f'使用 {self.rt} 完成低风险增量交付' if 'builder' in req.role else f'使用 {self.rt} 构建彻底解耦引擎',
                        'tradeoff': '快速稳妥' if 'builder' in req.role else '上限更高',
                        'biggest_risk': '扩展受限' if 'builder' in req.role else '改动面较大',
                        'mini_spec': '具体步骤',
                    },
                }

        def fake_get_driver(rt):
            return FakeDriver(rt)

        with patch('superagent.drivers.registry.get_driver', side_effect=fake_get_driver):
            slice_res = asyncio.run(run_parallel_spec_contrast(
                '路由引擎选型',
                {'goal_text': '双 CLI 平权'},
                backend='unified_driver',
                stance_runtimes={'builder': AGY_RUNTIME, 'challenger': CODEX_RUNTIME},
                allow_model_input=True,
                timeout_seconds=15.0,
            ))
        self.assertEqual(len(seen), 2)
        self.assertEqual({rt for rt, _, _ in seen}, {AGY_RUNTIME, CODEX_RUNTIME})
        self.assertTrue(all(mode == 'structured-only' for _, _, mode in seen))
        self.assertEqual(len(slice_res.options), 2)

    def test_orchestrator_execute_with_drivers_runs_parallel_worktrees_with_cross_vendor_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / 'repo'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
            subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=repo, check=True)
            subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=repo, check=True)
            (repo / 'backend').mkdir()
            (repo / 'frontend').mkdir()
            (repo / 'backend' / 'app.py').write_text('V = 1\n', encoding='utf-8')
            (repo / 'frontend' / 'ui.js').write_text('export const v = 1;\n', encoding='utf-8')
            subprocess.run(['git', 'add', '.'], cwd=repo, check=True)
            subprocess.run(['git', 'commit', '-q', '-m', 'init'], cwd=repo, check=True)

            with patch('superagent.goal_antigravity.executable', return_value='/trusted/agy'), patch(
                    'superagent.goal_antigravity.available_models', return_value=_fake_models()):
                profile = profiles.new_team_profile({
                    'intake': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-neon', 'effort': 'medium'},
                    'implementer': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-carbon', 'effort': 'high'},
                    'reviewer': {'runtime': CODEX_RUNTIME, 'model': 'gpt-6.2-sol', 'effort': 'high'},
                    'steward': {'runtime': DETERMINISTIC_RUNTIME, 'model': 'local-rules', 'effort': 'auto'},
                })

            invocations = []
            testcase = self

            class FakeDriver:
                def __init__(self, rt):
                    self.rt = rt

                def invoke(self, req):
                    invocations.append((self.rt, req.role, req.mode))
                    ws = Path(req.workspace)
                    if req.role == 'implementer':
                        if 'pkg-be' in req.prompt:
                            (ws / 'backend' / 'app.py').write_text('V = 2\n', encoding='utf-8')
                            planned = ['backend/app.py']
                        else:
                            (ws / 'frontend' / 'ui.js').write_text('export const v = 2;\n', encoding='utf-8')
                            planned = ['frontend/ui.js']
                        return {
                            'driver': self.rt,
                            'model': req.model,
                            'usage': {'total_tokens': 100},
                            'result': {
                                'summary': 'done',
                                'artifacts_planned': planned,
                                'self_checks': ['ok'],
                                'assumptions': [],
                                'l2_blocker': '',
                            },
                        }
                    if req.role == 'reviewer':
                        # 影子验收工作区必须能实际读到并行 Worker 写入后的新版内容
                        testcase.assertEqual((ws / 'backend' / 'app.py').read_text(encoding='utf-8'), 'V = 2\n')
                        testcase.assertEqual((ws / 'frontend' / 'ui.js').read_text(encoding='utf-8'), 'export const v = 2;\n')
                    return {
                        'driver': self.rt,
                        'model': req.model,
                        'result': {
                            'passed': True,
                            'evidence_summary': 'codex shadow verify ok',
                            'blocking_defects': [],
                            'assumption_warnings': [],
                        },
                    }

            async def host_verify(d, results, checks, bridge):
                return ShadowVerifyReport(passed=True, evidence_summary='host verified')

            dag = WorkPackageDAG('dag-dual', 'skip', [
                WorkPackageNode('pkg-be', '后端', 'backend', ['backend']),
                WorkPackageNode('pkg-fe', '前端', 'frontend', ['frontend']),
            ])
            with patch('superagent.drivers.registry.get_driver', side_effect=lambda rt: FakeDriver(rt)):
                res = asyncio.run(SuperAgentOrchestrator().execute_with_drivers(
                    ticket_id='wb-dual-1',
                    dag=dag,
                    workspace_root=str(repo),
                    profile=profile,
                    goal_text='并行更新前后端',
                    allow_model_input=True,
                    verifier_run_fn=host_verify,
                ))
            self.assertTrue(res.shadow_report.passed)
            self.assertEqual(res.package_results['pkg-be']['driver'], AGY_RUNTIME)
            self.assertEqual(res.package_results['pkg-be']['artifacts_written'], ['backend/app.py'])
            self.assertEqual(res.package_results['pkg-fe']['artifacts_written'], ['frontend/ui.js'])
            self.assertIn((CODEX_RUNTIME, 'reviewer', 'workspace-ro'), invocations)
            self.assertEqual(sum(1 for rt, role, mode in invocations if rt == AGY_RUNTIME and mode == 'workspace-rw'), 2)

            # 非法 package_id 必须拒绝
            bad_dag = WorkPackageDAG('dag-bad', 'skip', [WorkPackageNode('../evil', '非法', 'backend', ['backend'])])
            with self.assertRaises(ValueError):
                asyncio.run(SuperAgentOrchestrator().execute_with_drivers(
                    ticket_id='wb-dual-bad', dag=bad_dag, workspace_root=str(repo), profile=profile,
                    goal_text='bad', allow_model_input=True, verifier_run_fn=host_verify,
                ))
