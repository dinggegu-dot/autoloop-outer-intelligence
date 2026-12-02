import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from superagent.agy_sdk import AGENT_CATALOG, has_agy_sdk, resolve_antigravity_backend, sdk_runtime_status
from superagent.agy_sdk.agents import build_capability_worker_config
from superagent.agy_sdk.hooks_bridge import SuperAgentHooksBridge
from superagent.agy_sdk.policies import build_workspace_reader
from superagent.agy_sdk.recon import run_silent_recon
from superagent.agy_sdk.schemas import WorkPackageNode


class WorkspaceBoundaryTests(unittest.TestCase):
    def test_recon_reads_only_authorized_root_and_filters_reference_components(self):
        with tempfile.TemporaryDirectory() as directory:
            outer = Path(directory)
            repo = outer / 'repo'
            repo.mkdir()
            (repo / 'public.md').write_text('公开说明', encoding='utf-8')
            (outer / 'AGENTS.md').write_text('日常中文', encoding='utf-8')
            (repo / 'outside-link').symlink_to(outer / 'AGENTS.md')
            (repo / 'settings.json').write_text('{}', encoding='utf-8')
            (repo / 'shadow.db-wal').write_text('fixture', encoding='utf-8')
            output = run_silent_recon(
                goal_text='整理文档', repo_root=repo,
                local_references=[
                    {'name': 'display.md', 'relative_path': '.config/memo.md'},
                    {'name': 'reference.md', 'path': str(repo / 'outside-link')},
                    {'path': str(repo / 'public.md')},
                    None,
                ],
            )
            summary = json.dumps([item.to_dict() for item in output], ensure_ascii=False)
            self.assertIn('public.md', summary)
            self.assertNotIn(directory, summary)
            for blocked in ('AGENTS.md', 'outside-link', 'settings.json', 'shadow.db-wal',
                            'display.md', 'reference.md'):
                self.assertNotIn(blocked, summary)

    def test_read_tool_filters_protected_files_and_respects_explicit_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'repo'
            root.mkdir()
            main = root / 'README.md'
            main.write_text('safe fixture', encoding='utf-8')
            restricted = root / 'settings.json'
            restricted.write_text('protected fixture', encoding='utf-8')
            other = root.parent / 'notes.md'
            other.write_text('unrelated fixture', encoding='utf-8')
            link = root / 'alias.md'
            link.symlink_to(other)
            # 只使用合成的格式标记，用于核对本机文本过滤。
            guarded = root / 'sample.txt'
            guarded.write_text('-----BEGIN ' + 'PRIVATE KEY-----\nfixture', encoding='utf-8')
            reader = build_workspace_reader([str(root)])
            self.assertEqual(reader(str(main)), 'safe fixture')
            for unavailable in (restricted, other, link, guarded, Path('README.md')):
                self.assertIn('该文件不在授权范围', reader(str(unavailable)))

    def test_recon_excludes_private_unfinished_and_blind_history(self):
        approval = {'visibility': 'public', 'allow_recon_summary': True}
        open_row = dict(approval, status='running', return_notes=['live feedback'])
        private_row = {'visibility': 'owner', 'allow_recon_summary': True, 'status': 'completed'}
        masked_row = dict(approval, status='completed', blind_status={'active': True})
        rows = [open_row, private_row, masked_row, None]
        self.assertEqual(
            run_silent_recon(goal_text='合成任务', recent_tickets=rows, team_stats={'combos': rows[1:]}),
            [],
        )
        public = dict(approval, status='completed')
        self.assertEqual(run_silent_recon(
            goal_text='合成任务', local_references=[{'name': 'fixture.md'}], recent_tickets=[public],
            team_stats={'combos': [public]}, blind_mode=True,
        ), [])

    def test_status_exposes_configuration_signal_without_claiming_live_execution(self):
        with patch('superagent.agy_sdk.has_agy_sdk', return_value=True), patch(
            'superagent.agy_sdk._detect_auth_modes', return_value={'gemini_api_key': True}
        ):
            status = sdk_runtime_status()
        self.assertTrue(status['sdk_installed'])
        self.assertTrue(status['auth_config_detected'])
        self.assertFalse(status['auth_ready'])
        self.assertFalse(status['live_orchestration_enabled'])
        self.assertIsNone(status['active_backend'])
        for role in AGENT_CATALOG:
            self.assertNotIn('SubagentConfig', role['sdk_features'])
            self.assertFalse(any('RunCommand' in item for item in role['sdk_features']))

    def test_cli_detection_does_not_select_or_expose_a_live_backend(self):
        found = Path('/opt/fixture/agy')
        with patch('superagent.agy_sdk.find_agy_executable', return_value=found), patch(
            'superagent.agy_sdk._detect_auth_modes', return_value={}
        ):
            status = sdk_runtime_status()
            self.assertEqual(resolve_antigravity_backend(), 'deterministic')
        self.assertIs(status['agy_cli_detected'], True)
        self.assertIs(status['agy_cli_available'], False)
        self.assertIs(status['live_orchestration_enabled'], False)
        self.assertIs(status['auth_config_detected'], False)
        self.assertIsNone(status['active_backend'])
        self.assertEqual(status['recommended_backend'], 'deterministic')
        self.assertIn('真实调用仍关闭', status['setup_hint'])
        self.assertNotIn(str(found), json.dumps(status))
        with self.assertRaises(ValueError):
            resolve_antigravity_backend('unknown')


@unittest.skipUnless(has_agy_sdk(), '当前 Python 环境未安装 google-antigravity')
class InstalledSdkBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_policy_evaluates_real_sdk_tool_calls(self):
        from google.antigravity import types
        from google.antigravity.hooks import policy

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            allowed = root / 'allowed'
            allowed.mkdir()
            reference = root / 'readable.md'
            reference.write_text('approved fixture', encoding='utf-8')
            unrelated = root / 'unrelated.py'
            unrelated.write_text('unrelated fixture', encoding='utf-8')
            worker = build_capability_worker_config(
                package=WorkPackageNode('worker', '工作包', 'backend', ['allowed'], read_paths=['readable.md']),
                worktree_dir=str(root),
            )
            self.assertEqual(worker.budget_config.scope, types.BudgetScope.LIFETIME)
            self.assertFalse(worker.capabilities.enable_subagents)
            self.assertEqual(worker.capabilities.enabled_tools, [types.BuiltinTools.FINISH])
            self.assertEqual(len(worker.tools), 1)
            decide = policy.enforce(worker.policies)

            async def decision(name, args):
                return (await decide.run(None, types.ToolCall(name=name, args=args))).allow

            self.assertFalse(await decision('create_file', {'TargetFile': str(allowed / 'module.py')}))
            self.assertFalse(await decision('create_file', {'TargetFile': str(root / 'unrelated.py')}))
            self.assertFalse(await decision('create_file', {'TargetFile': str(allowed / 'settings.json')}))
            self.assertFalse(await decision('edit_file', {}))
            self.assertFalse(await decision('edit_file', {'TargetFile': str(allowed / 'module.py'), 'path': str(root)}))
            self.assertFalse(await decision('list_directory', {'path': str(root)}))
            self.assertFalse(await decision('run_command', {'command': 'python3 -m unittest'}))
            self.assertTrue(await decision('read_workspace_file', {'path': str(allowed / 'module.py')}))
            self.assertTrue(await decision('read_workspace_file', {'path': str(reference)}))
            self.assertFalse(await decision('read_workspace_file', {'path': str(unrelated)}))
            self.assertFalse(await decision('edit_file', {'TargetFile': str(reference)}))
            self.assertEqual(worker.tools[0](str(reference)), 'approved fixture')
            self.assertIn('该文件不在授权范围', worker.tools[0](str(unrelated)))
            proto, dynamic = policy._to_policy_config_proto(worker.policies)
            self.assertEqual(
                proto.workspace_containment,
                proto.WORKSPACE_CONTAINMENT_UNSPECIFIED,
            )
            self.assertTrue(dynamic)

    async def test_real_hooks_report_budget_and_watchdog_without_exposing_errors(self):
        from google.antigravity import types
        from google.antigravity.hooks import hooks

        bridge = SuperAgentHooksBridge(ticket_id='fixture', max_consecutive_errors=2)
        adapters = bridge.build_sdk_hooks(package_id='worker', agent_id='capability_worker',
                                          require_evidence_summary=True)

        def get(hook_type):
            return next(adapter for adapter in adapters if isinstance(adapter, hook_type))

        start = get(hooks.OnSessionStartHook)
        tool_error = get(hooks.OnToolErrorHook)
        post_tool = get(hooks.PostToolCallHook)
        before_tool = get(hooks.PreToolCallDecideHook)
        stop = get(hooks.StopHook)
        end = get(hooks.OnSessionEndHook)
        request = types.ToolCall(name='finish', args={})

        await start.run(None, None)
        await tool_error.run(None, ValueError('fixture private text'))
        await post_tool.run(None, types.ToolResult(name='finish', error='fixture failed'))
        await tool_error.run(None, ValueError('fixture private text'))
        self.assertFalse((await before_tool.run(None, request)).allow)
        self.assertNotIn('fixture private text', str(bridge.event_log))
        self.assertEqual(bridge.branch('worker').status, 'failed')

        await start.run(None, None)
        self.assertTrue((await before_tool.run(None, request)).allow)
        budget_result = await stop.run(None, types.StopArgs(stop_reason=types.StopReason.MAX_TOOL_CALLS_EXCEEDED))
        self.assertEqual(budget_result.decision, types.StopDecision.ALLOW_STOP)
        await end.run(None, None)
        self.assertEqual(bridge.branch('worker').status, 'failed')
        elapsed_ms = bridge.branch('worker').elapsed_ms
        await asyncio.sleep(0.01)
        self.assertEqual(bridge.branch('worker').elapsed_ms, elapsed_ms)

        await start.run(None, None)
        self.assertEqual((await stop.run(None, types.StopArgs())).decision, types.StopDecision.CONTINUE)
        self.assertEqual(
            (await stop.run(None, types.StopArgs(continuation_count=1))).decision,
            types.StopDecision.ALLOW_STOP,
        )
        self.assertEqual(bridge.branch('worker').status, 'failed')

    async def test_interaction_uses_actual_sdk_questions_and_clears_pending_state(self):
        from google.antigravity import types
        from google.antigravity.hooks import hooks

        prompts = []

        async def resolve(package_id, prompt):
            prompts.append((package_id, prompt))
            return {'responses': [{'selected_option_ids': ['confirm']}]}

        bridge = SuperAgentHooksBridge(ticket_id='fixture', interaction_resolver=resolve)
        adapters = bridge.build_sdk_hooks(package_id='router', agent_id='super_router')
        interaction = next(adapter for adapter in adapters if isinstance(adapter, hooks.OnInteractionHook))
        request = types.AskQuestionInteractionSpec(questions=[
            types.AskQuestionEntry(question='采用建议的选项吗？', options=[
                types.AskQuestionOption(id='confirm', text='采用'),
            ]),
        ])
        answer = await interaction.run(None, request)
        self.assertEqual(answer.responses[0].selected_option_ids, ['confirm'])
        self.assertEqual(prompts[0][1]['questions'][0]['question'], '采用建议的选项吗？')
        self.assertIsNone(bridge.branch('router').pending_l2_prompt)
        self.assertEqual(bridge.live_summary()['paused_branches'], [])

    async def test_contrast_config_uses_only_finish_and_registers_configured_model(self):
        from google.antigravity import types

        from superagent.agy_sdk.spec_contrast import run_parallel_spec_contrast

        configs = []
        prompts = []

        class OfflineAgent:
            def __init__(self, config):
                configs.append(config)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def chat(self, prompt):
                prompts.append(prompt)
                return self

            async def structured_output(self):
                return {'label': '合成选项', 'core_claim': '用合成测试验证固定输入'}

        with patch('google.antigravity.Agent', OfflineAgent):
            with self.assertRaises(ValueError):
                await run_parallel_spec_contrast('合成决策', {}, use_live_sdk=True, allow_model_input=1)
            self.assertEqual(configs, [])
            await run_parallel_spec_contrast(
                '合成决策', {'recon_summary': '只保留在本机'},
                use_live_sdk=True, allow_model_input=True, model='fixture-model',
            )
        self.assertEqual(len(configs), 2)
        self.assertTrue(all('合成决策' in prompt and '只保留在本机' not in prompt for prompt in prompts))
        for config in configs:
            self.assertEqual(config.capabilities.enabled_tools, [types.BuiltinTools.FINISH])
            self.assertFalse(config.capabilities.enable_subagents)
            self.assertFalse(config.tools)
            self.assertEqual(len(config.workspaces), 1)
            self.assertTrue(Path(config.workspaces[0]).name.startswith('agy-contrast-'))
            self.assertFalse(Path(config.workspaces[0]).exists())
            self.assertEqual([model.name for model in config.models if types.ModelType.TEXT in model.types],
                             ['fixture-model'])
