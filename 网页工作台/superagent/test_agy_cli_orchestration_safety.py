"""以合成回执验证 Antigravity CLI 编排的授权、写域和签发条件。"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from superagent.agy_sdk.agents import StewardAnalyzer, SuperAgentOrchestrator
from superagent.agy_sdk.confirmation_funnel import build_decision_board
from superagent.agy_sdk.schemas import ShadowVerifyReport, WorkPackageDAG, WorkPackageNode
from superagent.agy_sdk.spec_contrast import run_parallel_spec_contrast


class AgyCliOrchestrationSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_offline_defaults_and_blind_mode_do_not_start_online_contrast(self):
        with patch('superagent.agy_sdk.cli_backend.AgyCliBackend') as cli, patch(
            'superagent.agy_sdk.spec_contrast._run_sdk_contrast_stance', new_callable=AsyncMock
        ) as sdk:
            for backend in ('deterministic', 'auto'):
                contrast = await run_parallel_spec_contrast('索引方案', {}, backend=backend)
                self.assertIsNotNone(contrast)
            cli.assert_not_called()
            sdk.assert_not_awaited()

        runner = AsyncMock()
        options = dict(
            ticket_id='wb-' + '6' * 32,
            ticket_revision=1,
            goal_text='索引方案',
            explicit_unknowns=[{'tier': 'L2_LOAD_BEARING', 'needs_contrast': True}],
            blind_mode=True,
            contrast_runner=runner,
        )
        board = await build_decision_board(**options, backend='auto')
        self.assertEqual(board.contrast_slices, [])
        with self.assertRaises(ValueError):
            await build_decision_board(**options, backend='agy_cli', allow_model_input=True)
        runner.assert_not_awaited()

    async def test_contrast_checks_consent_and_timeout_before_invocation(self):
        runner = AsyncMock()
        for timeout in (True, '20', 0, float('nan'), float('inf'), 121):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                await run_parallel_spec_contrast('索引方案', {}, runner=runner, timeout_seconds=timeout)
        for backend in ('agy_cli', 'agy_sdk'):
            with self.subTest(backend=backend), self.assertRaises(ValueError):
                await run_parallel_spec_contrast(
                    '索引方案', {}, backend=backend, runner=runner, allow_model_input=1,
                )
        runner.assert_not_awaited()

    async def test_contrast_enforces_deadline_for_injected_backend(self):
        async def wait_for_release(*args, **kwargs):
            await asyncio.Event().wait()

        cli = SimpleNamespace(run_contrast_stance=AsyncMock(side_effect=wait_for_release))
        with self.assertRaisesRegex(ValueError, '超时'):
            await run_parallel_spec_contrast(
                '索引方案', {}, backend='agy_cli', cli_backend=cli,
                allow_model_input=True, timeout_seconds=0.05,
            )
        self.assertEqual(cli.run_contrast_stance.await_count, 2)

    async def test_failed_contrast_awaits_sibling_cancellation(self):
        sibling_started = asyncio.Event()
        sibling_stopped = asyncio.Event()

        async def runner(stance, _topic, _context):
            if stance == 'builder':
                await sibling_started.wait()
                raise RuntimeError('合成故障')
            sibling_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                sibling_stopped.set()

        with self.assertRaisesRegex(RuntimeError, '合成故障'):
            await run_parallel_spec_contrast('索引方案', {}, runner=runner)
        self.assertTrue(sibling_stopped.is_set())

    async def test_worker_model_pass_cannot_replace_host_evidence(self):
        cli = SimpleNamespace(
            run_worker_package=AsyncMock(return_value={'l2_blocker': '', 'artifacts_planned': ['app/index.py']}),
            run_shadow_prewarm=AsyncMock(return_value=['核对索引']),
            run_shadow_verify=AsyncMock(side_effect=lambda *a, **kw: ShadowVerifyReport(
                passed=True, evidence_summary='模型确认通过',
            )),
        )
        args = dict(
            ticket_id='wb-' + '5' * 32,
            goal_text='索引方案',
            dag=WorkPackageDAG('index', 'skip', [WorkPackageNode('pkg-a', '索引', 'backend', ['app'])]),
            allow_model_input=True,
            cli_backend=cli,
        )
        orchestrator = SuperAgentOrchestrator()
        result = await orchestrator.execute_with_agy_cli(**args)
        self.assertFalse(result.shadow_report.passed)
        self.assertEqual(result.status, 'needs_fast_repair')

        verifier = AsyncMock(return_value=ShadowVerifyReport(passed=True, evidence_summary='宿主记录合成检查结果'))
        result = await orchestrator.execute_with_agy_cli(**args, verifier_run_fn=verifier)
        self.assertTrue(result.shadow_report.passed)
        self.assertEqual(result.shadow_report.evidence_summary, '宿主记录合成检查结果')
        self.assertEqual(result.status, 'completed')

        cli.run_worker_package.return_value = {'l2_blocker': '', 'artifacts_planned': ['docs/index.md']}
        with self.assertRaisesRegex(ValueError, '范围外'):
            await orchestrator.execute_with_agy_cli(**args, verifier_run_fn=verifier)
        verifier.assert_awaited_once()

    async def test_l2_holds_its_dependencies_and_leaves_other_packages_running(self):
        async def worker(pkg, _bridge, **kwargs):
            path = f'{pkg.write_paths[0]}/deliverable.txt'
            return {'l2_blocker': '需批准范围' if pkg.package_id == 'pkg-a' else '', 'artifacts_planned': [path]}

        cli = SimpleNamespace(
            run_worker_package=AsyncMock(side_effect=worker),
            run_shadow_prewarm=AsyncMock(return_value=[]),
            run_shadow_verify=AsyncMock(),
        )
        verifier = AsyncMock()
        dag = WorkPackageDAG('l2', 'skip', [
            WorkPackageNode('pkg-a', '索引', 'backend', ['app']),
            WorkPackageNode('pkg-b', '文档', 'docs', ['docs']),
            WorkPackageNode('pkg-c', '配置', 'general', ['config'], depends_on=['pkg-a']),
        ])
        run = await SuperAgentOrchestrator().execute_with_agy_cli(
            ticket_id='wb-' + '5' * 32, goal_text='索引方案', dag=dag,
            allow_model_input=True, cli_backend=cli, verifier_run_fn=verifier,
        )
        self.assertEqual(run.status, 'partial_awaiting_l2')
        self.assertEqual(set(run.package_results), {'pkg-b'})
        self.assertEqual(set(run.paused_branches), {'pkg-a'})
        cli.run_shadow_verify.assert_not_awaited()
        verifier.assert_not_awaited()

    async def test_steward_defects_require_confirmation(self):
        cli = SimpleNamespace(run_steward_triage=AsyncMock(return_value=SimpleNamespace(
            structured_output={'auto_fix_defects': ['索引条数超限']},
            model='fixture-model',
        )))
        items = await StewardAnalyzer.distill_insights_with_agy_cli(allow_model_input=True, cli_backend=cli)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0].auto_applicable)
