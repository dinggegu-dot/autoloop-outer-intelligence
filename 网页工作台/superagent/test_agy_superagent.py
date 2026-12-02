"""AGY SDK SuperAgent 四核编排、并发决策断面对比与五步确认漏斗回归测试。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from superagent.agy_sdk import has_agy_sdk, sdk_runtime_status
from superagent.agy_sdk.agents import (
    BranchL2PauseRequired,
    StewardAnalyzer,
    SuperAgentOrchestrator,
    build_capability_worker_config,
    build_shadow_verifier_config,
    build_steward_config,
    build_super_router_config,
    synthesize_horizontal_dag,
)
from superagent.agy_sdk.confirmation_funnel import (
    apply_decision_board_answers,
    build_decision_board,
    project_decision_board_for_feishu,
)
from superagent.agy_sdk.hooks_bridge import SuperAgentHooksBridge
from superagent.agy_sdk.policies import evaluate_mandate_action
from superagent.agy_sdk.recon import run_silent_recon
from superagent.agy_sdk.schemas import (
    ShadowVerifyReport,
    BatchedDecisionBoard,
    ContrastOption,
    DecisionQuestion,
    WorkPackageDAG,
    WorkPackageNode,
    get_pydantic_schemas,
)
from superagent.agy_sdk.spec_contrast import arbitrate_contrast, run_parallel_spec_contrast


class AgySuperAgentUnitTests(unittest.TestCase):
    def test_runtime_status_never_exposes_secrets(self):
        status = sdk_runtime_status()
        self.assertEqual(len(status['agents']), 4)
        self.assertIn('auth_ready', status)
        self.assertIn('supported_backends', status)
        serialized = json.dumps(status, ensure_ascii=False)
        self.assertNotIn('AIza', serialized)

    def test_dag_rejects_write_overlap_and_cycles(self):
        # 并行工作包写入域重叠必须被拦截
        with self.assertRaises(ValueError):
            WorkPackageDAG(
                dag_id='dag-overlap',
                contrast_mode='skip',
                packages=[
                    WorkPackageNode('pkg-a', '包 A', 'frontend', ['网页工作台/frontend']),
                    WorkPackageNode('pkg-b', '包 B', 'frontend', ['网页工作台/frontend/decision_board.js']),
                ],
            )
        # 有前后依赖关系的允许共用目录
        ordered = WorkPackageDAG(
            dag_id='dag-ordered',
            contrast_mode='skip',
            packages=[
                WorkPackageNode('pkg-a', '包 A', 'frontend', ['网页工作台/frontend']),
                WorkPackageNode('pkg-b', '包 B', 'frontend', ['网页工作台/frontend/decision_board.js'], depends_on=['pkg-a']),
            ],
        )
        self.assertEqual(len(ordered.packages), 2)
        # 环依赖必须被拦截
        with self.assertRaises(ValueError):
            WorkPackageDAG(
                dag_id='dag-cycle',
                contrast_mode='skip',
                packages=[
                    WorkPackageNode('pkg-a', '包 A', 'backend', ['a'], depends_on=['pkg-b']),
                    WorkPackageNode('pkg-b', '包 B', 'frontend', ['b'], depends_on=['pkg-a']),
                ],
            )

    def test_umbrella_mandate_policies_enforce_l0_l2_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            allowed_file = str(Path(tmp) / 'src' / 'app.py')
            outside_file = str(Path(tmp).parent / 'outside-work-package-fixture.py')
            # 执行者仅可读取工作包已授权路径
            res = evaluate_mandate_action(
                role='capability_worker', tool_name='read_workspace_file',
                args={'Path': allowed_file}, read_roots=[tmp],
            )
            self.assertEqual(res['decision'], 'allow')
            # 越权写目录被拒
            res2 = evaluate_mandate_action(
                role='capability_worker', tool_name='read_workspace_file',
                args={'Path': outside_file}, read_roots=[tmp],
            )
            self.assertEqual(res2['decision'], 'deny')
            # 只读角色禁止写入
            res3 = evaluate_mandate_action(
                role='shadow_verifier', tool_name='create_file',
                args={'Path': allowed_file}, read_roots=[tmp],
            )
            self.assertEqual(res3['decision'], 'deny')
            # shell 验证由宿主执行，审批状态不提升 SDK 的内置工具权限
            for tier in ('L0', 'L2'):
                command = evaluate_mandate_action(
                    role='capability_worker', tool_name='run_command', mandate_tier=tier,
                    args={'CommandLine': 'python3 -m unittest -q'}, read_roots=[tmp],
                )
                self.assertEqual(command['decision'], 'deny')
                self.assertEqual(command['tier'], 'L2')

    def test_silent_recon_filters_sensitive_files_and_extracts_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'AGENTS.md').write_text('用日常中文汇报。独立分支提交，推送到 GitHub 前跑本地回归，推后集中审计。', encoding='utf-8')
            (root / 'README.md').write_text('# Demo', encoding='utf-8')
            (root / 'secrets.env').write_text('synthetic-fixture', encoding='utf-8')
            (root / 'private.json').write_text('{}', encoding='utf-8')

            facts = run_silent_recon(
                goal_text='给工作台与飞书双端加功能',
                repo_root=root,
                local_references=[{'name': 'spec.md'}, {'name': 'master.key'}],
                recent_tickets=[{'visibility': 'public', 'allow_recon_summary': True, 'status': 'completed',
                                 'return_notes': ['评语合成原文']}],
                team_stats={'combos': [{'visibility': 'public', 'allow_recon_summary': True,
                                        'label': '小队合成名称'}]},
            )
            text = json.dumps([f.to_dict() for f in facts], ensure_ascii=False)
            self.assertIn('AGENTS.md', text)
            self.assertIn('spec.md', text)
            self.assertIn('有 1 条已完结的公开历史工单', text)
            self.assertIn('有 1 个公开小队组合', text)
            self.assertNotIn('评语合成原文', text)
            self.assertNotIn('小队合成名称', text)
            self.assertNotIn('secrets.env', text)
            self.assertNotIn('private.json', text)
            self.assertNotIn('master.key', text)

    def test_parallel_spec_contrast_runs_concurrently_and_arbitrates_consensus_vs_divergence(self):
        async def _run():
            async def slow_divergent(stance, topic, _ctx):
                await asyncio.sleep(0.08)
                if stance == 'builder':
                    return ContrastOption(
                        'opt-builder', 'builder', 'SQLite FTS5',
                        '在现有 SQLite 数据库内启用原生 FTS5 索引，零新增进程依赖且毫秒级检索。',
                        '仅支持关键字与词法匹配', '语义近义词召回较弱',
                    )
                return ContrastOption(
                    'opt-challenger', 'challenger', '本地向量索引',
                    '独立部署嵌入模型向量检索服务，实现跨语种语义召回与高阶聚类排序。',
                    '需额外部署嵌入模型与内存占用', '启动链路和故障面显著增大',
                )

            div = await run_parallel_spec_contrast('检索底层选型', {'goal_text': '全局检索'}, runner=slow_divergent)
            self.assertFalse(div.converged)
            self.assertTrue(div.needs_human_decision)
            self.assertEqual(len(div.core_diffs), 3)
            # 并发运行总耗时应显著小于串行两路叠加
            self.assertLess(div.wall_clock_ms, div.serial_equivalent_ms)

            # 实质共识时自动合并避坑点，0 打扰直走
            b = ContrastOption('opt-b', 'builder', '方案 A', '在现有 SQLite 内增量新增 FTS5 索引与只读查询接口', '改动小', '冷启动慢')
            c = ContrastOption('opt-c', 'challenger', '方案 B', '在现有 SQLite 内增量新增 FTS5 索引与只读查询接口并加分页上限', '改动小', '防止大查询拖慢主库')
            conv = arbitrate_contrast('检索索引', b, c)
            self.assertTrue(conv.converged)
            self.assertFalse(conv.needs_human_decision)
            self.assertTrue(conv.merged_guardrails)

        asyncio.run(_run())

    def test_five_step_confirmation_funnel_caps_questions_and_supports_one_click_submit(self):
        async def _run():
            explicit = [
                {'item_id': f'lb-{i}', 'topic': f'承重墙问题 {i}', 'tier': 'L2_LOAD_BEARING',
                 'reversibility': 'irreversible', 'reason': '影响核心架构', 'default_decision': f'推荐方案 {i}',
                 'needs_contrast': (i == 1)}
                for i in range(1, 7)
            ] + [
                {'item_id': 'auto-1', 'topic': '按钮文案', 'tier': 'L0_AUTO_DEFAULT',
                 'reversibility': 'trivial', 'reason': '可逆', 'default_decision': '沿用默认'},
                {'item_id': 'asm-1', 'topic': '旧数据兼容', 'tier': 'L1_ASSUMPTION_LOG',
                 'reversibility': 'moderate', 'reason': '交付 Diff 复核', 'default_decision': '增量可选字段'},
            ]
            board = await build_decision_board(
                ticket_id='wb-' + 'a' * 32,
                ticket_revision=3,
                goal_text='重构多 Agent 架构并同步前端界面与飞书卡片',
                explicit_unknowns=explicit,
            )
            # 硬上限：单轮最多 4 个承重墙问题，其余延后
            self.assertLessEqual(len(board.load_bearing_questions), 4)
            self.assertEqual(board.deferred_question_count, 2)
            self.assertEqual(len(board.auto_defaults), 1)
            self.assertEqual(len(board.assumption_log), 1)
            self.assertTrue(board.skeleton_preview)

            # 一键「全部按推荐方案直接开工」
            confirmed = apply_decision_board_answers(board, use_all_recommended=True)
            self.assertTrue(confirmed.used_all_recommended)
            self.assertEqual(len(confirmed.answers), len(board.load_bearing_questions))
            self.assertIn('已确认执行期假设', confirmed.formatted_clarification_text)

            # 飞书卡片投影
            feishu = project_decision_board_for_feishu(board)
            self.assertEqual(set(feishu), {'summary_lines'})
            self.assertIn('工作台', feishu['summary_lines'][0])

        asyncio.run(_run())

    def test_decision_board_rejects_over_four_questions_or_over_two_rounds(self):
        q = lambda i: DecisionQuestion(f'q{i}', f'题 {i}', '原因', 'a', [{'id': 'a', 'label': 'A'}])
        with self.assertRaises(ValueError):
            BatchedDecisionBoard('b1', 't1', 1, 1, 2, 'sum', load_bearing_questions=[q(i) for i in range(5)])
        with self.assertRaises(ValueError):
            BatchedDecisionBoard('b2', 't1', 1, 3, 2, 'sum', load_bearing_questions=[q(1)])

    def test_horizontal_dag_executes_workers_and_shadow_verifier_in_parallel(self):
        async def _run():
            orch = SuperAgentOrchestrator()
            dag = synthesize_horizontal_dag(
                ticket_id='wb-' + 'b' * 32,
                goal_text='同时改造后端接口、前端界面与飞书双端卡片',
            )
            self.assertGreaterEqual(len(dag.packages), 3)

            async def worker(pkg, _bridge):
                await asyncio.sleep(0.08)
                return {'files': [pkg.write_paths[0] + '/ok.txt']}

            async def prewarm(_dag, _bridge):
                await asyncio.sleep(0.07)
                return ['shadow-check-1', 'shadow-check-2']

            async def verify(dag, results, checks, _bridge):
                self.assertEqual(set(results), {pkg.package_id for pkg in dag.packages})
                return ShadowVerifyReport(
                    passed=True, prewarm_checks_ready=checks,
                    evidence_summary='合成独立检查已验证预期工作包和完成清单。',
                )

            result = await orch.execute_dag(
                ticket_id='wb-' + 'b' * 32,
                dag=dag,
                worker_fn=worker,
                verifier_prewarm_fn=prewarm,
                verifier_run_fn=verify,
            )
            self.assertEqual(result.status, 'completed')
            self.assertTrue(result.shadow_report.passed)
            self.assertEqual(result.serial_depth, 2)
            # 3 个 Worker + 影子预热并跑，加速比应显著 > 1.8
            self.assertGreater(result.speedup_ratio, 1.8)

        asyncio.run(_run())

    def test_branch_isolated_l2_pause_does_not_block_sibling_workers(self):
        async def _run():
            orch = SuperAgentOrchestrator()
            dag = WorkPackageDAG(
                dag_id='dag-l2',
                contrast_mode='skip',
                packages=[
                    WorkPackageNode('pkg-a', '需要 L2 确认的包', 'backend', ['backend']),
                    WorkPackageNode('pkg-b', '可独立完成的包', 'frontend', ['frontend']),
                ],
            )

            async def worker(pkg, _bridge):
                if pkg.package_id == 'pkg-a':
                    raise BranchL2PauseRequired('pkg-a', '需要扩大目录权限', [{'id': 'allow', 'label': '批准'}])
                await asyncio.sleep(0.03)
                return {'done': True}

            result = await orch.execute_dag(ticket_id='t-l2', dag=dag, worker_fn=worker)
            self.assertEqual(result.status, 'partial_awaiting_l2')
            self.assertIn('pkg-a', result.paused_branches)
            self.assertIn('pkg-b', result.package_results)
            self.assertTrue(result.package_results['pkg-b']['done'])

        asyncio.run(_run())

    def test_parallel_blind_contrast_runs_in_1x_wall_clock(self):
        async def _run():
            orch = SuperAgentOrchestrator()

            async def cand_a():
                await asyncio.sleep(0.08)
                return {'candidate': 'A'}

            async def cand_b():
                await asyncio.sleep(0.08)
                return {'candidate': 'B'}

            res = await orch.run_parallel_blind_contrast(
                ticket_id='t-blind', candidate_a_fn=cand_a, candidate_b_fn=cand_b,
            )
            self.assertEqual(res['mode'], 'blind_parallel')
            self.assertGreater(res['speedup_ratio'], 1.4)

        asyncio.run(_run())

    def test_steward_analyzer_distills_repeated_returns_and_triages_pr_audit(self):
        insights = StewardAnalyzer.distill_insights(
            return_annotations=[
                '新生成的图片必须直接铺在 README 表面，不要只放文字链接',
                '新生成的图片必须直接铺在 README 表面，不要只放文字链接',
                '某次一次性拼写错误',
            ],
            team_stats={
                'combos': [
                    {'label': 'Sol + Antigravity', 'first_pass_rate': 0.90, 'avg_duration_seconds': 95, 'runs': 8},
                    {'label': '旧串行组合', 'first_pass_rate': 0.50, 'avg_duration_seconds': 420, 'runs': 6},
                ],
            },
            pr_audit_comments=[
                {'id': 'c1', 'path': 'server.py', 'body': '缺少 revision 上限整数校验'},
                {'id': 'c2', 'path': 'ui.js', 'body': '此处属于产品交互方向取舍，需确认是否默认展开'},
            ],
        )
        kinds = {item.kind for item in insights}
        self.assertEqual(kinds, {'repeated_feedback_rule', 'routing_optimization', 'pr_audit_triage'})
        pr_item = next(i for i in insights if i.kind == 'pr_audit_triage')
        self.assertEqual(len(pr_item.payload['auto_fix_defects']), 1)
        self.assertEqual(len(pr_item.payload['human_tradeoffs']), 1)

    def test_outer_channels_card_projects_decision_board_for_feishu(self):
        import outer_channels

        board = asyncio.run(build_decision_board(
            ticket_id='wb-' + 'c' * 32,
            ticket_revision=2,
            goal_text='重构多 Agent 并行编排与飞书双端卡片交互',
        )).to_dict()
        draft = {
            'id': 'wb-' + 'c' * 32,
            'status': 'AWAITING_CLARIFICATION',
            'revision': 2,
            'goal_revision': 1,
            'acceptance_revision': 0,
            'summary': '多 Agent 重构',
            'question': {'question_id': 'q-1', 'question_text': '请确认关键分叉', 'options': []},
            'decision_board': board,
            'ticket_team': False,
        }
        board['skeleton_preview'] = ['仅本机可见的合成样例']
        for team in (False, True):
            rendered = outer_channels.card(dict(draft, ticket_team=team))
            self.assertNotIn('decision_board_id', rendered['binding'])
            self.assertNotIn('仅本机可见的合成样例', rendered['body'])
            self.assertIn('请回工作台', rendered['body'])
            self.assertFalse(any(action[0] == 'outer_board_recommended' for action in rendered['actions']))

    @unittest.skipUnless(has_agy_sdk(), 'google-antigravity SDK 未在当前 Python 解释器安装')
    def test_real_google_antigravity_sdk_configs_and_schemas_validate(self):
        """在安装了 google-antigravity 的 Python 3.12 环境中真实校验全部 4 个 Agent 配置与钩子。"""
        with tempfile.TemporaryDirectory() as tmp:
            bridge = SuperAgentHooksBridge(ticket_id='wb-' + 'd' * 32)
            schemas = get_pydantic_schemas()
            self.assertIn('ContrastOptionModel', schemas)
            self.assertIn('DecisionBoardModel', schemas)
            self.assertIn('ShadowVerifyModel', schemas)

            router_cfg = build_super_router_config(workspaces=[tmp], hooks_bridge=bridge)
            worker_cfg = build_capability_worker_config(
                package=WorkPackageNode('pkg-be', '后端包', 'backend', ['src']),
                worktree_dir=tmp,
                hooks_bridge=bridge,
            )
            verifier_cfg = build_shadow_verifier_config(workspaces=[tmp], hooks_bridge=bridge)
            steward_cfg = build_steward_config(workspaces=[tmp], hooks_bridge=bridge)

            self.assertFalse(router_cfg.capabilities.enable_subagents)
            self.assertFalse(router_cfg.subagents)
            self.assertNotIn('run_command', worker_cfg.capabilities.enabled_tools)
            self.assertEqual(verifier_cfg.budget_config.max_model_calls, 6)
            self.assertEqual(steward_cfg.budget_config.max_model_calls, 6)


if __name__ == '__main__':
    unittest.main()
