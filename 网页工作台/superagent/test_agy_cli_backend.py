"""免 API Key 的 Google Antigravity (`agy` CLI) 四核并发适配器与权限边界测试。"""
from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from superagent.agy_sdk import (
    AgyCliBackend,
    AgyCliError,
    ShadowVerifyReport,
    choose_model_for_role,
    list_cli_models,
    resolve_antigravity_backend,
    sdk_runtime_status,
)
from superagent.agy_sdk.agents import StewardAnalyzer, SuperAgentOrchestrator
from superagent.agy_sdk import cli_backend as cli_module
from superagent.agy_sdk.cli_backend import parse_cli_models_output
from superagent.agy_sdk.schemas import WorkPackageDAG, WorkPackageNode
from superagent.agy_sdk.spec_contrast import run_parallel_spec_contrast


async def _verify_synthetic_delivery(dag, package_results, prewarm_checks, bridge):
    return ShadowVerifyReport(passed=True, evidence_summary='宿主已独立验证合成交付')


class AgyCliBackendTests(unittest.TestCase):
    def _enable_synthetic_transport(self):
        # 测试入口只能执行本地合成程序，无法解析已安装 agy 或继承账号环境。
        fixtures = {}
        self._fixtures = fixtures
        for target, replacement in (
            ('_require_live_boundary', lambda _: None),
            ('_valid_executable', lambda path: path if path in fixtures else None),
            ('_sandboxed_command', lambda path, staging, args: [*fixtures[path], *args]),
        ):
            guard = patch.object(cli_module, target, replacement)
            guard.start()
            self.addCleanup(guard.stop)
        cli_module._MODEL_LIST_CACHE.clear()
        self.addCleanup(cli_module._MODEL_LIST_CACHE.clear)

    def _write_mock_agy_cli(self, directory: Path, *, mode: str = 'ok') -> Path:
        py_impl = directory / f'mock_agy_impl_{mode}.py'
        py_impl.write_text(
            'import json, os, sys, time, uuid\n'
            f'MODE = {mode!r}\n'
            'args = sys.argv[1:]\n'
            'if "models" in args:\n'
            '    if MODE == "empty_models":\n'
            '        sys.exit(0)\n'
            '    print("gemini-4-neon-medium\\tGemini 4 Neon (Medium)")\n'
            '    print("gemini-4-neon-low\\tGemini 4 Neon (Low)")\n'
            '    print("gemini-4-carbon-medium\\tGemini 4 Carbon (Medium)")\n'
            '    print("gemini-4-carbon-high\\tGemini 4 Carbon (High)")\n'
            '    sys.exit(0)\n'
            'model = args[args.index("--model") + 1]\n'
            'schema = json.loads(open(args[args.index("--json-schema") + 1], encoding="utf-8").read())\n'
            'conv_id = str(uuid.uuid4())\n'
            'if MODE == "auth_required":\n'
            '    print(json.dumps({"event": "result", "result": {"error": "authentication required"}}), flush=True)\n'
            '    sys.exit(0)\n'
            'if MODE == "step_before_init":\n'
            '    print(json.dumps({"event": "step_update", "step_update": {}}), flush=True)\n'
            'if MODE == "bad_session":\n'
            '    conv_id = 234\n'
            'perm = "auto" if MODE == "bad_perm" else "strict"\n'
            'print(json.dumps({"event": "init", "conversation_id": conv_id, "init": {\n'
            '    "cwd": os.getcwd(), "model": model, "permission_mode": perm, "json_schema": schema\n'
            '}}), flush=True)\n'
            'line = sys.stdin.readline()\n'
            'prompt = (json.loads(line).get("message") or {}).get("content") or ""\n'
            'if MODE in ("tool_escape", "empty_tool"):\n'
            '    print(json.dumps({"event": "step_update", "step_update": {\n'
            '        "conversation_id": conv_id, "step_type": "agent_response", "state": "ACTIVE", "tool_info": {} if MODE == "empty_tool" else {"name": "bash"}\n'
            '    }}), flush=True)\n'
            '    sys.exit(0)\n'
            'print(json.dumps({"event": "step_update", "step_update": {\n'
            '    "conversation_id": conv_id, "step_type": "agent_response", "state": "DONE",\n'
            '    "usage": {"input_tokens": 100, "output_tokens": 40, "cache_read_tokens": 25, "thinking_tokens": 15, "total_tokens": 180}\n'
            '}}), flush=True)\n'
            'if MODE == "event_budget":\n'
            '    print("\\n" * 1100, flush=True)\n'
            'time.sleep(0.08)\n'
            'if MODE == "bad_schema":\n'
            '    out = {"wrong_field": 123}\n'
            'elif "option_id" in schema.get("properties", {}):\n'
            '    if "opt-builder" in prompt:\n'
            '        out = {"option_id": "opt-builder", "label": "务实最小改动", "core_claim": "复用现有 SQLite 账本增量新增 FTS5 索引",\n'
            '               "tradeoff": "依赖零新增", "biggest_risk": "语义近义词较弱", "mini_spec": "单库 FTS5 虚拟表"}\n'
            '    else:\n'
            '        out = {"option_id": "opt-challenger", "label": "独立向量引擎", "core_claim": "新增本地嵌入模型与向量检索服务实现跨语种语义召回",\n'
            '               "tradeoff": "语义召回上限高但内存占用大", "biggest_risk": "维护两个进程", "mini_spec": "独立嵌入向量索引"}\n'
            'elif "artifacts_planned" in schema.get("properties", {}):\n'
            '    blocker = "需扩大只读目录之外写入范围" if (MODE == "l2_blocker" and "pkg-a" in prompt) else ""\n'
            '    path = "backend/ok.py" if "pkg-a" in prompt else "frontend/ok.py"\n'
            '    out = {"summary": f"工作包计划({model})", "artifacts_planned": [path],\n'
            '           "self_checks": ["unittest 通过"], "assumptions": ["保持向后兼容"], "l2_blocker": blocker}\n'
            'elif "risk_focus" in schema.get("properties", {}):\n'
            '    out = {"checks": ["check:boundary", "check:schema"], "risk_focus": ["写入域隔离"]}\n'
            'elif "blocking_defects" in schema.get("properties", {}):\n'
            '    out = {"passed": True, "evidence_summary": "全部并行工作包通过影子取证验收", "blocking_defects": [], "assumption_warnings": []}\n'
            'elif "parallel_packages" in schema.get("properties", {}):\n'
            '    out = {"mandate_tier": "L1", "summary_line": "已拆为 2 个无冲突并行包", "skeleton_preview": ["后端包", "前端包"],\n'
            '           "parallel_packages": [{"package_id": "pkg-a", "title": "后端", "capability": "backend", "write_paths": ["backend"], "acceptance_focus": ["单测"]}],\n'
            '           "load_bearing_topics": []}\n'
            'else:\n'
            '    out = {"auto_fix_defects": ["缺少 revision 上限校验"], "human_tradeoffs": ["默认展开方向需拍板"],\n'
            '           "candidate_rules": ["新图必须铺在 README 表面"], "routing_recommendation": "常规任务优先用 Carbon 并行"}\n'
            'print(json.dumps({"event": "result", "result": {\n'
            '    "conversation_id": conv_id, "status": "SUCCESS", "structured_output": out\n'
            '}}), flush=True)\n'
            'if MODE == "trailer":\n'
            '    print(json.dumps({"event": "init"}), flush=True)\n'
            'if MODE == "failed_exit":\n'
            '    sys.exit(2)\n',
            encoding='utf-8',
        )
        py_impl.chmod(0o700)
        if hasattr(self, '_fixtures'):
            self._fixtures[py_impl] = (sys._base_executable, '-I', '-B', str(py_impl))
        return py_impl

    def test_models_parser_role_tiering_and_status_signal(self):
        raw = (
            '\r\x1b[2K⠋ Fetching models...\r\x1b[2K'
            'gemini-4-neon-medium\tGemini 4 Neon (Medium)\n'
            'gemini-4-neon-low\tGemini 4 Neon (Low)\n'
            'gemini-4-carbon-medium   Gemini 4 Carbon (Medium)\n'
            'gemini-4-carbon-high\tGemini 4 Carbon (High)\n'
            'gemini-4-neon-medium\tDuplicate Should Be Skipped\n'
            '--- divider ---\n'
        )
        slugs = [m['slug'] for m in parse_cli_models_output(raw)]
        self.assertEqual(slugs, [
            'gemini-4-neon-medium', 'gemini-4-neon-low', 'gemini-4-carbon-medium', 'gemini-4-carbon-high',
        ])
        self.assertEqual(choose_model_for_role('super_router', slugs), 'gemini-4-neon-medium')
        self.assertEqual(choose_model_for_role('spec_contrast_builder', slugs), 'gemini-4-neon-low')
        self.assertEqual(choose_model_for_role('spec_contrast_challenger', slugs), 'gemini-4-neon-medium')
        self.assertEqual(choose_model_for_role('capability_worker', slugs), 'gemini-4-carbon-medium')
        self.assertEqual(choose_model_for_role('shadow_verifier', slugs), 'gemini-4-neon-low')
        self.assertEqual(choose_model_for_role('steward', slugs), 'gemini-4-neon-low')
        self.assertEqual(choose_model_for_role('capability_worker', slugs, override='gemini-4-carbon-high'), 'gemini-4-carbon-high')
        self.assertEqual(resolve_antigravity_backend('agy_cli'), 'agy_cli')
        status = sdk_runtime_status()
        self.assertIn('agy_cli_available', status)
        self.assertIn('recommended_backend', status)
        self.assertFalse(status['live_orchestration_enabled'])

    def test_agy_cli_requires_explicit_model_input_consent(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                cli = AgyCliBackend(executable=self._write_mock_agy_cli(Path(tmp), mode='ok'), use_seatbelt=False)
                dag = WorkPackageDAG('dag-consent', 'skip', [WorkPackageNode('pkg-a', '后端', 'backend', ['backend'])])
                with self.assertRaises(ValueError):
                    await cli.run_super_router_triage(goal_text='未授权测试')
                with self.assertRaises(ValueError):
                    await run_parallel_spec_contrast('选型', {}, backend='agy_cli', cli_backend=cli)
                with self.assertRaises(ValueError):
                    await SuperAgentOrchestrator().execute_with_agy_cli(
                        ticket_id='wb-' + '1' * 32, goal_text='未授权', dag=dag, cli_backend=cli,
                    )
                with self.assertRaises(ValueError):
                    await StewardAnalyzer.distill_insights_with_agy_cli(return_annotations=['test'], cli_backend=cli)
                with self.assertRaises(ValueError):
                    await SuperAgentOrchestrator().plan_ticket(
                        ticket_id='wb-' + '1' * 32, ticket_revision=1, goal_text='盲评禁止在线对比',
                        explicit_unknowns=[{'tier': 'L2_LOAD_BEARING', 'needs_contrast': True}],
                        backend='agy_cli', cli_backend=cli, allow_model_input=True, blind_mode=True,
                    )

        asyncio.run(_run())

    def test_agy_cli_drives_all_four_agents_concurrently_without_api_key(self):
        self._enable_synthetic_transport()
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                mock_exe = self._write_mock_agy_cli(tmp_path, mode='ok')
                models = await asyncio.to_thread(list_cli_models, mock_exe, allow_model_input=True)
                self.assertEqual(len(models), 4)

                cli = AgyCliBackend(executable=mock_exe, use_seatbelt=False)
                # 1. Super-Router + 真并行对比
                router_receipt = await cli.run_super_router_triage(
                    goal_text='重构后端与前端并行架构', allow_model_input=True,
                )
                self.assertEqual(router_receipt.model, 'gemini-4-neon-medium')
                self.assertEqual(router_receipt.usage.get('cache_read_tokens'), 25)
                self.assertEqual(router_receipt.usage.get('thinking_tokens'), 15)

                contrast = await run_parallel_spec_contrast(
                    '检索底层选型', {'goal_text': '全局检索'},
                    backend='agy_cli', cli_backend=cli, allow_model_input=True,
                )
                self.assertFalse(contrast.converged)
                self.assertTrue(contrast.needs_human_decision)
                self.assertLess(contrast.wall_clock_ms, contrast.serial_equivalent_ms)

                # 2 & 3. Capability Workers ‖ Shadow Verifier 真并行
                dag = WorkPackageDAG(
                    dag_id='dag-agy-cli',
                    contrast_mode='spec_slice_parallel',
                    packages=[
                        WorkPackageNode('pkg-a', '后端编排包', 'backend', ['backend']),
                        WorkPackageNode('pkg-b', '前端看板包', 'frontend', ['frontend']),
                    ],
                )
                events = []
                orch = SuperAgentOrchestrator(emit_event=events.append)
                run_res = await orch.execute_with_agy_cli(
                    ticket_id='wb-' + 'e' * 32,
                    goal_text='并跑后端与前端工作包',
                    dag=dag,
                    allow_model_input=True,
                    cli_backend=cli,
                    verifier_run_fn=_verify_synthetic_delivery,
                )
                self.assertEqual(run_res.status, 'completed')
                self.assertTrue(run_res.shadow_report.passed)
                self.assertEqual(run_res.package_results['pkg-a']['model'], 'gemini-4-carbon-medium')
                self.assertGreater(run_res.speedup_ratio, 1.3)
                self.assertTrue(any(e.get('kind') == 'agy_cli_init' for e in events))

                # 4. Steward 异步旁路管家
                insights = await StewardAnalyzer.distill_insights_with_agy_cli(
                    allow_model_input=True,
                    return_annotations=['新图必须铺在 README 表面', '新图必须铺在 README 表面'],
                    pr_audit_comments=[{'path': 'server.py', 'body': '缺少 revision 上限校验'}],
                    cli_backend=cli,
                )
                self.assertEqual({i.kind for i in insights}, {'repeated_feedback_rule', 'routing_optimization', 'pr_audit_triage'})

                # 单分支 L2 暂停隔离：pkg-a 暂停，pkg-b 照常完成
                l2_cli = AgyCliBackend(executable=self._write_mock_agy_cli(tmp_path, mode='l2_blocker'), use_seatbelt=False)
                l2_res = await orch.execute_with_agy_cli(
                    ticket_id='wb-' + 'f' * 32, goal_text='L2 隔离测试', dag=dag, allow_model_input=True, cli_backend=l2_cli,
                    verifier_run_fn=_verify_synthetic_delivery,
                )
                self.assertEqual(l2_res.status, 'partial_awaiting_l2')
                self.assertIn('pkg-a', l2_res.paused_branches)
                self.assertIn('pkg-b', l2_res.package_results)

        asyncio.run(_run())

    def test_agy_cli_rejects_protocol_tampering_and_auth_errors(self):
        self._enable_synthetic_transport()
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                for mode, expected_code in (
                    ('auth_required', 'auth_required'),
                    ('bad_perm', 'config_mismatch'),
                    ('tool_escape', 'unexpected_request'),
                    ('empty_tool', 'unexpected_request'),
                    ('step_before_init', 'config_mismatch'),
                    ('bad_session', 'invalid_protocol'),
                    ('bad_schema', 'invalid_output'),
                    ('empty_models', 'models_unavailable'),
                    ('event_budget', 'invalid_protocol'),
                    ('trailer', 'invalid_protocol'),
                    ('failed_exit', 'invalid_protocol'),
                ):
                    cli = AgyCliBackend(executable=self._write_mock_agy_cli(tmp_path, mode=mode), use_seatbelt=False)
                    with self.assertRaises(AgyCliError) as ctx:
                        await cli.run_steward_triage(allow_model_input=True, return_annotations=['test'])
                    self.assertEqual(ctx.exception.code, expected_code, f'mode={mode}')

        asyncio.run(_run())


    def test_sandbox_disabled_blocks_both_subprocess_entry_points(self):
        cli = AgyCliBackend(use_seatbelt=False)
        with patch.object(cli_module, '_managed_process') as spawn:
            with self.assertRaises(ValueError):
                list_cli_models(allow_model_input=1)
            with self.assertRaises(AgyCliError) as blocked:
                list_cli_models(use_seatbelt=False, allow_model_input=True)
            self.assertEqual(blocked.exception.code, 'sandbox_unavailable')
            with self.assertRaises(AgyCliError) as blocked:
                asyncio.run(cli.run_steward_triage(allow_model_input=True))
            self.assertEqual(blocked.exception.code, 'sandbox_unavailable')
            spawn.assert_not_called()

    def test_unverified_sandbox_never_launches_program(self):
        with patch.object(cli_module.sys, 'platform', 'darwin'), \
                patch.object(cli_module, '_valid_executable', return_value=Path('/usr/bin/sandbox-exec')), \
                patch.object(cli_module, '_managed_process') as spawn:
            with self.assertRaises(AgyCliError) as blocked:
                asyncio.run(AgyCliBackend().run_steward_triage(allow_model_input=True))
            self.assertEqual(blocked.exception.code, 'sandbox_unverified')
            spawn.assert_not_called()

    def test_executable_trust_rejects_symlinks_and_mutable_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            wrapper = self._write_mock_agy_cli(parent)
            link = parent / 'symlink'
            link.symlink_to('/usr/bin/true')
            self.assertIsNone(cli_module._valid_executable(wrapper))
            self.assertIsNone(cli_module._valid_executable(link))
        self.assertIsNone(cli_module._valid_executable(Path('agy')))

    def test_profile_and_environment_exclude_host_access(self):
        with cli_module._cli_staging() as tmp:
            staging = Path(tmp)
            cli_module._prepare_staging(staging)
            profile = cli_module._build_seatbelt(Path('/usr/bin/true'), staging)
            env = cli_module._cli_env(staging)
            self.assertIn('(deny default)', profile)
            self.assertIn('(deny network* process-fork)', profile)
            self.assertEqual(profile.count('(allow process-exec'), 1)
            self.assertNotIn('/usr/bin/security', profile)
            self.assertEqual(set(env), {'PATH', 'HOME', 'TMPDIR', 'LANG'})
            for key in ('HOME', 'TMPDIR'):
                self.assertEqual(Path(env[key]).parent, staging)
                self.assertEqual(Path(env[key]).stat().st_mode & 0o777, 0o700)
            self.assertEqual(staging.stat().st_mode & 0o777, 0o700)

    def test_timeout_and_cancellation_reap_synthetic_groups(self):
        self._enable_synthetic_transport()

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                executable = self._write_mock_agy_cli(Path(tmp))
                cli = AgyCliBackend(executable=executable)
                models = [{'slug': 'gemini-4-neon-medium', 'label': 'Gemini 4 Neon (Medium)'}]
                with patch.object(cli_module, '_list_cli_models', return_value=models), \
                        patch.object(cli_module, '_sandboxed_command', return_value=['/bin/sleep', '30']), \
                        patch.object(cli_module.os, 'killpg', wraps=os.killpg) as kill_group:
                    with self.assertRaises(AgyCliError) as blocked:
                        await cli.run_steward_triage(allow_model_input=True, timeout_seconds=1)
                    self.assertEqual(blocked.exception.code, 'timeout')
                    pid, signum = kill_group.call_args.args
                    self.assertEqual(signum, signal.SIGKILL)
                    with self.assertRaises(ProcessLookupError):
                        os.killpg(pid, 0)

                    spawned = asyncio.Event()
                    original_spawn = asyncio.create_subprocess_exec

                    async def notify_spawn(*args, **kwargs):
                        process = await original_spawn(*args, **kwargs)
                        spawned.set()
                        return process

                    with patch.object(asyncio, 'create_subprocess_exec', side_effect=notify_spawn):
                        running = asyncio.create_task(cli.run_steward_triage(allow_model_input=True))
                        await asyncio.wait_for(spawned.wait(), timeout=15)
                        running.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await running
                    pid, signum = kill_group.call_args.args
                    self.assertEqual(signum, signal.SIGKILL)
                    with self.assertRaises(ProcessLookupError):
                        os.killpg(pid, 0)

        asyncio.run(run())

    def test_cache_copies_model_entries_and_refreshes_after_expiry(self):
        self._enable_synthetic_transport()

        async def run():
            launches = []

            @contextlib.asynccontextmanager
            async def model_transport(command, staging, *, stdin):
                launches.append(command)
                stream = asyncio.StreamReader()
                stream.feed_data(b'gemini-4-neon-medium\tGemini 4 Neon (Medium)\n')
                stream.feed_eof()
                yield SimpleNamespace(stdout=stream, wait=AsyncMock(return_value=0))

            with tempfile.TemporaryDirectory() as tmp, patch.object(cli_module, '_managed_process', model_transport):
                executable = self._write_mock_agy_cli(Path(tmp))
                first = await cli_module._list_cli_models(executable, 12)
                self.assertEqual(len(first), 1)
                first[0]['slug'] = 'modified'
                original = await cli_module._list_cli_models(executable, 12)
                self.assertEqual(original[0]['slug'], 'gemini-4-neon-medium')
                self.assertEqual(len(launches), 1)

                key, (expires, rows) = next(iter(cli_module._MODEL_LIST_CACHE.items()))
                cli_module._MODEL_LIST_CACHE[key] = (expires - 100, rows)
                self.assertEqual(await cli_module._list_cli_models(executable, 12), original)
                self.assertEqual(len(launches), 2)
        asyncio.run(run())

    def test_live_seatbelt_profile_and_two_key_unlock_guards(self):
        with self.assertRaises(ValueError):
            AgyCliBackend(live_boundary_approved=1)
        with self.assertRaises(ValueError):
            AgyCliBackend(blocked_ports=(True,))
        with self.assertRaises(ValueError):
            AgyCliBackend(blocked_ports=(70000,))

        # 即使开启 live_boundary_approved=True，关闭 Seatbelt 仍必须立即拦截
        cli_no_sb = AgyCliBackend(use_seatbelt=False, live_boundary_approved=True)
        with patch.object(cli_module, '_managed_process') as spawn:
            with self.assertRaises(AgyCliError) as blocked:
                asyncio.run(cli_no_sb.run_steward_triage(allow_model_input=True))
            self.assertEqual(blocked.exception.code, 'sandbox_unavailable')
            spawn.assert_not_called()

        # 未通过 Google 代码签名的普通脚本必须被 _valid_agy_executable 拒绝
        with tempfile.TemporaryDirectory() as tmp:
            fake = self._write_mock_agy_cli(Path(tmp))
            self.assertIsNone(cli_module._valid_agy_executable(fake))

        # 实时 Seatbelt 策略必须保持 (deny default)、仅只读钥匙串并明确封禁 8765 与试点端口
        with cli_module._cli_staging() as tmp:
            staging = Path(tmp)
            fake_home = staging / 'fake_owner_home'
            (fake_home / 'Library/Keychains').mkdir(parents=True)
            (fake_home / 'Library/Preferences').mkdir(parents=True)
            (fake_home / 'Library/Preferences/com.apple.security.plist').write_text('fixture', encoding='utf-8')
            cli_module._prepare_staging(staging, link_keychain=True, owner_home=fake_home)
            self.assertTrue((staging / 'home/Library/Keychains').is_symlink())
            self.assertTrue((staging / 'home/Library/Preferences/com.apple.security.plist').is_symlink())

            profile = cli_module._build_live_seatbelt(
                Path('/Applications/Gemini.app/Contents/Helpers/agy'),
                staging,
                owner_home=fake_home,
                blocked_ports=(8876,),
            )
            self.assertIn('(deny default)', profile)
            self.assertIn('(deny network-outbound (remote tcp "localhost:8765"))', profile)
            self.assertIn('(deny network-bind (local tcp "localhost:8765"))', profile)
            self.assertIn('(deny network-inbound (local tcp "localhost:8765"))', profile)
            self.assertIn('(deny network-outbound (remote tcp "localhost:8876"))', profile)
            self.assertIn('(deny network-bind (local tcp "localhost:8876"))', profile)
            self.assertIn('(deny network-inbound (local tcp "localhost:8876"))', profile)
            self.assertIn('(allow network-outbound (remote tcp "*:443"))', profile)
            self.assertIn('(deny file-write* (subpath "' + str(fake_home / 'Library/Keychains'), profile)
            self.assertNotIn('(allow file-write* (subpath "' + str(fake_home / 'Library/Keychains'), profile)
            self.assertNotIn(str(fake_home / 'Documents'), profile)
            self.assertNotIn(str(fake_home / '.ssh'), profile)
            self.assertNotIn(str(fake_home / '.codex'), profile)

        # 同属 Google TeamIdentifier 但 Identifier 不是 agy/cli 的其他二进制必须被拒绝
        with tempfile.TemporaryDirectory() as tmp:
            other_google = self._write_mock_agy_cli(Path(tmp))
            fake_verify = SimpleNamespace(returncode=0, stdout='', stderr='')
            fake_inspect = SimpleNamespace(returncode=0, stdout='', stderr='Identifier=com.google.Chrome\nTeamIdentifier=EQHXZ8M8AV\n')
            cli_module._CODESIGN_CACHE.clear()
            with patch.object(cli_module.subprocess, 'run', side_effect=[fake_verify, fake_inspect]):
                self.assertFalse(cli_module._verify_google_codesign(other_google))
            cli_module._CODESIGN_CACHE.clear()


if __name__ == '__main__':
    unittest.main()
