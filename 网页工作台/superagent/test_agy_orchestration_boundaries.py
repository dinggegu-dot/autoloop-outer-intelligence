"""使用合成工单验证确认漏斗与横向 DAG 的执行边界。"""
from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from .agy_sdk.agents import BranchL2PauseRequired, SuperAgentOrchestrator
from .agy_sdk.confirmation_funnel import apply_decision_board_answers, build_decision_board
from .agy_sdk.schemas import ShadowVerifyReport, WorkPackageDAG, WorkPackageNode
from .agy_sdk.spec_contrast import run_parallel_spec_contrast


def package(key: str, path: str, dependencies: list[str] | None = None) -> WorkPackageNode:
    return WorkPackageNode(key, key, 'general', [path], depends_on=dependencies or [])


class DecisionBoardBoundaries(unittest.IsolatedAsyncioTestCase):
    async def test_round_two_only_contains_deferred_questions(self):
        unknowns = [{
            'item_id': f'topic-{i}', 'tier': 'L2_LOAD_BEARING',
        } for i in range(6)]
        parameters = dict(ticket_id='ticket', ticket_revision=0, goal_text='隔离试单', explicit_unknowns=unknowns)
        first = await build_decision_board(**parameters)
        second = await build_decision_board(**parameters, round_index=2)
        self.assertEqual(first.deferred_question_count, 2)
        self.assertEqual([q.question_id for q in second.load_bearing_questions], ['topic-4', 'topic-5'])
        self.assertEqual(second.deferred_question_count, 0)
        with self.assertRaises(ValueError):
            await build_decision_board(**parameters, round_index=True)
        with self.assertRaises(ValueError):
            await build_decision_board(**parameters, round_index=3)

    async def test_strict_validation_applies_to_serialized_boards_and_answers(self):
        board = await build_decision_board(
            ticket_id='ticket', ticket_revision=0, goal_text='隔离试单',
            explicit_unknowns=[{'item_id': 'topic', 'tier': 'L2_LOAD_BEARING'}],
        )
        data = board.to_dict()
        with self.assertRaises(ValueError):
            apply_decision_board_answers(data)
        with self.assertRaises(ValueError):
            apply_decision_board_answers(data, use_all_recommended=True, selections={'extra': 'extra'})
        with self.assertRaises(ValueError):
            apply_decision_board_answers(data, use_all_recommended=True, custom_notes={'topic': 42})
        with self.assertRaises(ValueError):
            apply_decision_board_answers(
                dict(data, load_bearing_questions=data['load_bearing_questions'] * 5),
                use_all_recommended=True,
            )
        with self.assertRaises(ValueError):
            apply_decision_board_answers(dict(data, round_index=1.0), use_all_recommended=True)
        record = apply_decision_board_answers(data, selections={'topic': 'topic-alt'})
        self.assertEqual(record.answers, {'topic': 'topic-alt'})

    async def test_blind_mode_skips_contrast_and_sdk_requires_separate_consent(self):
        kwargs = dict(
            ticket_id='ticket', ticket_revision=0, goal_text='合成场景',
            explicit_unknowns=[{'tier': 'L2_LOAD_BEARING', 'needs_contrast': True}],
        )
        runner = AsyncMock()
        plan = await SuperAgentOrchestrator().plan_ticket(**kwargs, contrast_runner=runner, blind_mode=True)
        runner.assert_not_awaited()
        self.assertEqual(plan.dag.contrast_mode, 'blind_parallel')
        self.assertEqual(len(plan.decision_board.load_bearing_questions), 1)
        with patch('superagent.agy_sdk.spec_contrast._run_sdk_contrast_stance', new_callable=AsyncMock) as sdk:
            with self.assertRaises(ValueError):
                await run_parallel_spec_contrast('合成对比', {}, use_live_sdk=True)
            with self.assertRaises(ValueError):
                await SuperAgentOrchestrator().plan_ticket(
                    **kwargs, use_live_sdk=True, allow_model_input=True, blind_mode=True,
                )
            sdk.assert_not_awaited()


class DagBoundaries(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_normalized_overlap_and_out_of_scope_report(self):
        with self.assertRaises(ValueError):
            WorkPackageDAG('overlap', 'skip', [package('a', 'nested//./scope'), package('b', 'NESTED/scope/sub')])
        with self.assertRaises(ValueError):
            package('invalid', '../outside')
        pkg = package('a', 'nested/scope')
        dag = WorkPackageDAG('writes', 'skip', [pkg], shadow_verifier_enabled=False)
        worker = AsyncMock(return_value={'files': ['nested/elsewhere/report.txt']})
        with self.assertRaises(ValueError):
            await SuperAgentOrchestrator().execute_dag(ticket_id='ticket', dag=dag, worker_fn=worker)

    async def test_pause_releases_ready_sibling_work(self):
        dag = WorkPackageDAG('dag', 'skip', [
            package('paused', 'a'),
            package('peer', 'b'),
            package('fast', 'c'),
            package('next', 'd', ['fast']),
        ], shadow_verifier_enabled=False)
        sibling_continued = asyncio.Event()

        async def worker(pkg, _bridge):
            if pkg.package_id == 'paused':
                raise BranchL2PauseRequired(pkg.package_id, '确认合成选项')
            if pkg.package_id == 'peer':
                await asyncio.wait_for(sibling_continued.wait(), timeout=2)
            if pkg.package_id == 'next':
                sibling_continued.set()
            return {'files': [f'{pkg.write_paths[0]}/report.txt']}

        result = await SuperAgentOrchestrator().execute_dag(ticket_id='ticket', dag=dag, worker_fn=worker)
        self.assertEqual(result.status, 'partial_awaiting_l2')
        self.assertEqual(set(result.package_results), {'peer', 'fast', 'next'})
        self.assertEqual(set(result.paused_branches), {'paused'})
        self.assertEqual(result.serial_depth, 2)

    async def test_sdk_style_branch_pause_blocks_only_its_dependents(self):
        dag = WorkPackageDAG('dag', 'skip', [
            package('paused', 'a'),
            package('dependent', 'b', ['paused']),
            package('sibling', 'c'),
        ], shadow_verifier_enabled=False)

        async def worker(pkg, bridge):
            if pkg.package_id == 'dependent':
                self.fail('未确认分支的后继不得开工')
            if pkg.package_id == 'paused':
                branch = bridge.branch(pkg.package_id)
                branch.status = 'awaiting_l2'
                branch.pending_l2_prompt = {'prompt': '确认合成选项'}
            else:
                await asyncio.sleep(0.04)
            return {}

        result = await SuperAgentOrchestrator().execute_dag(ticket_id='ticket', dag=dag, worker_fn=worker)
        self.assertEqual(set(result.package_results), {'sibling'})
        self.assertEqual(set(result.paused_branches), {'paused'})
        snapshots = {row['package_id']: row for row in result.telemetry['all_branches']}
        self.assertLess(snapshots['paused']['elapsed_ms'], snapshots['sibling']['elapsed_ms'])

    async def test_failed_worker_stays_failed_and_blocks_only_its_dependencies(self):
        dag = WorkPackageDAG('dag', 'skip', [
            package('failed', 'a'),
            package('dependent', 'b', ['failed']),
            package('sibling', 'c'),
        ])
        visited = []

        async def worker(pkg, bridge):
            visited.append(pkg.package_id)
            if pkg.package_id == 'failed':
                bridge.branch('failed').status = 'failed'
            return {'files': [pkg.write_paths[0] + '/done.md']}

        verifier = AsyncMock(return_value=ShadowVerifyReport(passed=True, evidence_summary='合成部分验收结果'))
        outcome = await SuperAgentOrchestrator().execute_dag(
            ticket_id='ticket', dag=dag, worker_fn=worker, verifier_run_fn=verifier,
        )
        self.assertCountEqual(visited, ['failed', 'sibling'])
        self.assertEqual(outcome.status, 'needs_fast_repair')
        self.assertEqual(set(outcome.package_results), {'sibling'})
        self.assertFalse(outcome.shadow_report.passed)
        branches = {row['package_id']: row['status'] for row in outcome.telemetry['all_branches']}
        self.assertEqual(branches['failed'], 'failed')

    async def test_enabled_shadow_verifier_needs_independent_evidence(self):
        dag = WorkPackageDAG('dag', 'skip', [package('one', 'a')])
        worker = AsyncMock(return_value={'files': ['a/report.md']})
        for verifier in (None, AsyncMock(return_value=ShadowVerifyReport(passed=True))):
            outcome = await SuperAgentOrchestrator().execute_dag(
                ticket_id='ticket', dag=dag, worker_fn=worker, verifier_run_fn=verifier,
            )
            self.assertEqual(outcome.status, 'needs_fast_repair')
            self.assertFalse(outcome.shadow_report.passed)
            self.assertIn('缺少独立验收', outcome.shadow_report.evidence_summary)

    def test_shadow_verifier_id_is_reserved_when_enabled(self):
        with self.assertRaisesRegex(ValueError, '不可占用影子取证分支名称'):
            WorkPackageDAG('dag', 'skip', [package('shadow-verifier', 'a')])
