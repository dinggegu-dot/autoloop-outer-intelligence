"""双 CLI 平权驱动层（WP1）单元测试：动态模型解析、S2 单层 Seatbelt、三模式协议与 Profile v7。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest import TestCase
from unittest.mock import patch

from superagent import team_profiles as profiles
from superagent.drivers.agy_driver import (
    AgyDriver,
    build_single_seatbelt_policy,
    parse_agy_models_output,
)
from superagent.drivers.base import (
    AGY_RUNTIME,
    CODEX_RUNTIME,
    DETERMINISTIC_RUNTIME,
    MODE_STRUCTURED_ONLY,
    MODE_WORKSPACE_RO,
    MODE_WORKSPACE_RW,
    DriverError,
    DriverRequest,
)
from superagent.drivers.registry import required_providers, runtime_status_snapshot
from superagent.goal_team_handoff import draft_read_recorded


def _fake_agy_script(path: Path, body: str) -> Path:
    path.write_text(f'#!{sys.executable}\n{body}\n', encoding='utf-8')
    path.chmod(0o700)
    return path


class DualCliDriversTest(TestCase):
    def test_dynamic_model_discovery_supports_known_and_newly_unlocked_models(self):
        raw = '\n'.join([
            'Fetching models...\rModel\tDisplay Name',
            '---',
            'gemini-4-neon-low\tGemini 4 Neon (Low)',
            'gemini-4-neon-high\tGemini 4 Neon (High)',
            'gemini-5-nova-medium\tGemini 5 Nova (Medium)',
            'claude-sonnet-5-5-thinking\tClaude Sonnet 5.5 (Thinking)',
            'BAD SLUG!\tIgnored',
        ])
        parsed = parse_agy_models_output(raw)
        self.assertIn('gemini-4-neon', parsed['models'])
        self.assertIn('gemini-5-nova', parsed['models'])
        self.assertEqual(parsed['models']['gemini-5-nova'], 'Gemini 5 Nova')
        self.assertEqual(list(parsed['efforts']['gemini-4-neon'].keys()), ['low', 'high'])
        self.assertEqual(parsed['efforts']['gemini-5-nova'], {'medium': 'gemini-5-nova-medium'})
        self.assertEqual(parsed['efforts']['claude-sonnet-5-5'], {'auto': 'claude-sonnet-5-5-thinking'})

    def test_single_seatbelt_policy_enforces_mode_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            prog = root / 'agy'
            stg = root / 'stg'
            ws = root / 'ws'
            secret = root / 'outside'
            ro = build_single_seatbelt_policy(prog, stg, workspace=ws, mode=MODE_WORKSPACE_RO, private_directories=(secret,))
            rw = build_single_seatbelt_policy(prog, stg, workspace=ws, mode=MODE_WORKSPACE_RW, private_directories=(secret,))
            self.assertIn('(deny process-exec)', ro)
            self.assertIn(f'(deny file-write* (subpath "{ws}"))', ro)
            self.assertIn(f'(deny file-read* file-write* (subpath "{secret}"))', ro)
            self.assertNotIn('(deny process-exec)', rw)
            self.assertIn(f'(allow file-read* file-write* (subpath "{ws}"))', rw)
            self.assertIn('.gemini/antigravity-cli/bin', rw)
            self.assertIn('(deny network-outbound (remote tcp "*:8765"))', rw)

    def test_profile_v7_supports_outer_inner_dynamic_models_and_provider_consent(self):
        available = {
            'gemini-4-neon': {'medium': 'gemini-4-neon-medium'},
            'gemini-5-nova': {'high': 'gemini-5-nova-high'},
        }
        with patch('superagent.goal_antigravity.executable', return_value='/trusted/agy'), patch(
                'superagent.goal_antigravity.available_models', return_value=available):
            pure_agy = profiles.new_team_profile({
                'intake': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-neon', 'effort': 'medium'},
                'acceptance': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'coordinator': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'lead': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'advisor': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'design_advisor': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'implementer': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'reviewer': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-neon', 'effort': 'medium'},
                'steward': {'runtime': DETERMINISTIC_RUNTIME, 'model': 'local-rules', 'effort': 'auto'},
            })
            self.assertEqual(pure_agy['version'], profiles.UNIFIED_CLI_PARITY_VERSION)
            self.assertTrue(profiles.supported(pure_agy))
            self.assertEqual(required_providers(pure_agy), ('antigravity',))
            self.assertFalse(profiles.uses_codex(pure_agy))
            self.assertTrue(profiles.uses_antigravity(pure_agy))
            self.assertEqual(profiles.outer_role_selection(pure_agy, 'intake_assessor'), (AGY_RUNTIME, 'gemini-4-neon', 'medium'))
            self.assertEqual(profiles.outer_role_selection(pure_agy, 'goal_coordinator'), (AGY_RUNTIME, 'gemini-5-nova', 'high'))
            caps = profiles.role_capabilities(pure_agy, 'implementer')
            self.assertTrue(caps['native_workspace'])
            self.assertTrue(caps['shell'])
            self.assertTrue(caps['write_workspace'])

            # 即使未来离线后模型目录为空，已冻结的 v7 工单依然受支持
            with patch('superagent.goal_antigravity.executable', return_value=None):
                self.assertTrue(profiles.supported(pure_agy))

            # 混搭配置同时要求两家软件授权
            mixed = profiles.new_team_profile({
                'intake': {'runtime': AGY_RUNTIME, 'model': 'gemini-4-neon', 'effort': 'medium'},
                'implementer': {'runtime': AGY_RUNTIME, 'model': 'gemini-5-nova', 'effort': 'high'},
                'reviewer': {'runtime': CODEX_RUNTIME, 'model': 'gpt-6.2-sol', 'effort': 'high'},
            })
            self.assertEqual(required_providers(mixed), ('codex', 'antigravity'))

            # 预设清单包含全 Codex、全 Antigravity 和跨软件混搭
            opts = profiles.team_options()
            preset_ids = [p['id'] for p in opts['presets']]
            self.assertEqual(preset_ids, ['all_codex', 'all_antigravity', 'cross_vendor'])
            self.assertTrue(all(p['available'] for p in opts['presets']))

    def test_agy_driver_workspace_ro_records_verified_candidate_reads_and_blocks_disallowed_tools(self):
        with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
            root = Path(tmp).resolve()
            ws = root / 'repo'
            out_dir = root / 'out'
            ws.mkdir()
            out_dir.mkdir()
            target = ws / 'src' / 'mod_247.py'
            target.parent.mkdir(parents=True)
            target.write_text('NEEDLE = "aurora-9173"\n', encoding='utf-8')
            expected_sha = hashlib.sha256(target.read_bytes()).hexdigest()

            stub = _fake_agy_script(root / 'fake_agy.py', r'''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if 'models' in args:
    print('gemini-4-neon-low\tGemini 4 Neon (Low)')
    raise SystemExit(0)
schema = json.loads(Path(args[args.index('--json-schema') + 1]).read_text())
settings = json.loads(Path(args[args.index('--settings') + 1]).read_text())
cwd = os.getcwd()
conv = '11111111-2222-4333-8444-555555555555'
print(json.dumps({'event': 'init', 'conversation_id': conv, 'init': {
    'cwd': cwd, 'model': 'gemini-4-neon', 'permission_mode': settings['toolPermission'], 'json_schema': schema,
}}), flush=True)
_ = sys.stdin.readline()
mode = os.environ.get('FAKE_AGY_TEST_CASE', 'ro_ok')
if mode == 'ro_ok':
    p = str(Path(cwd) / 'src' / 'mod_247.py')
    print(json.dumps({'event': 'step_update', 'step_update': {
        'conversation_id': conv, 'step_type': 'tool',
        'tool_info': {'name': 'read_file', 'parameters': {'Path': p}, 'output': 'NEEDLE = "aurora-9173"'},
    }}), flush=True)
    print(json.dumps({'event': 'result', 'result': {
        'conversation_id': conv, 'status': 'SUCCESS',
        'structured_output': {'needle': 'aurora-9173'},
        'usage': {'input_tokens': 100, 'output_tokens': 20, 'total_tokens': 120},
    }}), flush=True)
elif mode == 'disallowed_tool':
    print(json.dumps({'event': 'step_update', 'step_update': {
        'conversation_id': conv, 'step_type': 'tool',
        'tool_info': {'name': 'read_url_content', 'parameters': {'Url': 'https://example.com'}, 'output': 'hi'},
    }}), flush=True)
elif mode == 'subagent_step':
    print(json.dumps({'event': 'step_update', 'step_update': {
        'conversation_id': conv, 'step_type': 'subagent',
        'subagent_info': {'name': 'sneaky'},
    }}), flush=True)
elif mode == 'nullable_error_and_partial_read':
    p = str(Path(cwd) / 'src' / 'mod_247.py')
    print(json.dumps({'event': 'step_update', 'step_update': {
        'conversation_id': conv, 'step_type': 'tool',
        'tool_info': {'name': 'read_file', 'parameters': {'Path': p, 'StartLine': 1, 'EndLine': 1}, 'output': 'NEEDLE', 'error': None},
    }}), flush=True)
    print(json.dumps({'event': 'result', 'result': {
        'conversation_id': conv, 'status': 'SUCCESS',
        'structured_output': {'needle': 'partial'},
        'usage': {'input_tokens': 10, 'output_tokens': 5, 'total_tokens': 15},
    }}), flush=True)
''')
            # 默认构造必须强制 Apple 开发者签名校验，未签名二进制不可用
            strict_driver = AgyDriver(executable=stub)
            self.assertIsNone(strict_driver.executable())
            strict_probe = strict_driver.probe()
            self.assertTrue(strict_probe.installed)
            self.assertFalse(strict_probe.available)
            self.assertFalse(strict_probe.signed_verified)

            driver = AgyDriver(executable=stub, require_codesign=False)
            schema = {
                'type': 'object',
                'properties': {'needle': {'type': 'string'}},
                'required': ['needle'],
                'additionalProperties': False,
            }
            # 在单测中绕过真实 sandbox-exec（因沙箱嵌套环境不允许再嵌套调用），直接验证驱动协议、工具门禁与取证
            with patch('superagent.drivers.agy_driver._SANDBOX_EXEC', Path('/usr/bin/env')):
                # 把 [env, '-f', policy, stub, ...] 替换成直接执行 [stub, ...]
                orig_supervise = __import__('superagent.drivers.agy_driver', fromlist=['_supervise'])._supervise
                def direct_supervise(command, output_dir, record_dir, env, cwd=None):
                    # 剥离 [sandbox-exec, -f, policy] 前缀，仅保留 stub 命令
                    return orig_supervise(command[3:], output_dir, record_dir, {**env, 'FAKE_AGY_TEST_CASE': os.environ.get('FAKE_AGY_TEST_CASE', 'ro_ok')}, cwd=cwd)

                with patch('superagent.drivers.agy_driver._supervise', side_effect=direct_supervise), patch.object(
                        driver, 'discover_models', return_value={'gemini-4-neon': {'low': 'gemini-4-neon-low'}}):
                    req = DriverRequest(
                        role='advisor', mode=MODE_WORKSPACE_RO, model='gemini-4-neon', effort='low',
                        prompt='find needle', schema=schema, workspace=ws, output_dir=out_dir,
                        deadline=time.monotonic() + 20,
                    )
                    receipt = driver.invoke(req)
                    self.assertEqual(receipt['result'], {'needle': 'aurora-9173'})
                    self.assertEqual(receipt['usage']['total_tokens'], 120)
                    self.assertTrue(draft_read_recorded(
                        receipt['tools'], {'src/mod_247.py': expected_sha}, ['src/mod_247.py'], antigravity=True,
                    ))

                    # 越权外网工具必须被立即阻断（每次角色调用独立 output_dir）
                    out_dir_2 = root / 'out2'
                    out_dir_2.mkdir()
                    req2 = DriverRequest(
                        role='advisor', mode=MODE_WORKSPACE_RO, model='gemini-4-neon', effort='low',
                        prompt='find needle', schema=schema, workspace=ws, output_dir=out_dir_2,
                        deadline=time.monotonic() + 20,
                    )
                    with patch.dict(os.environ, {'FAKE_AGY_TEST_CASE': 'disallowed_tool'}):
                        with self.assertRaises(DriverError) as ctx:
                            driver.invoke(req2)
                        self.assertEqual(ctx.exception.code, 'unexpected_request')

                    # 隐式 subagent 步骤必须被阻断
                    out_dir_3 = root / 'out3'
                    out_dir_3.mkdir()
                    req3 = DriverRequest(
                        role='advisor', mode=MODE_WORKSPACE_RO, model='gemini-4-neon', effort='low',
                        prompt='find needle', schema=schema, workspace=ws, output_dir=out_dir_3,
                        deadline=time.monotonic() + 20,
                    )
                    with patch.dict(os.environ, {'FAKE_AGY_TEST_CASE': 'subagent_step'}):
                        with self.assertRaises(DriverError) as ctx:
                            driver.invoke(req3)
                        self.assertEqual(ctx.exception.code, 'unexpected_request')

                    # 非主线程（如 TeamDispatcher / asyncio.to_thread）调用不能因 signal.signal() 崩溃，
                    # 且 error=None 视为成功但部分行读取不得伪造全文件 candidate_reads 证明
                    out_dir_4 = root / 'out4'
                    out_dir_4.mkdir()
                    req4 = DriverRequest(
                        role='advisor', mode=MODE_WORKSPACE_RO, model='gemini-4-neon', effort='low',
                        prompt='find needle', schema=schema, workspace=ws, output_dir=out_dir_4,
                        deadline=time.monotonic() + 20,
                    )
                    import threading
                    thread_out = {}
                    def _run_in_worker_thread():
                        try:
                            thread_out['receipt'] = driver.invoke(req4)
                        except BaseException as exc:
                            thread_out['error'] = exc
                    with patch.dict(os.environ, {'FAKE_AGY_TEST_CASE': 'nullable_error_and_partial_read'}):
                        t = threading.Thread(target=_run_in_worker_thread)
                        t.start()
                        t.join(timeout=15)
                    self.assertNotIn('error', thread_out, repr(thread_out.get('error')))
                    self.assertEqual(thread_out['receipt']['tools'][0]['status'], 'completed')
                    self.assertNotIn('candidate_reads', thread_out['receipt']['tools'][0])

    def test_seatbelt_policy_ordering_and_real_sandbox_exec_enforcement(self):
        with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
            root = Path(tmp).resolve()
            staging = root / 'staging'
            staging.mkdir()
            role_parent = root / 'attempt'
            role_dir = role_parent / 'role-1'
            ws = role_dir / 'materials'
            ws.mkdir(parents=True)
            (ws / 'allowed.txt').write_text('ok-data', encoding='utf-8')
            secret_in_ws = ws / 'secret.env'
            secret_in_ws.write_text('TOP_SECRET', encoding='utf-8')
            outside_file = role_parent / 'sibling_ticket.json'
            outside_file.write_text('SIBLING', encoding='utf-8')

            policy_ro = build_single_seatbelt_policy(
                Path('/bin/sh'), staging, workspace=ws, mode=MODE_WORKSPACE_RO,
                private_directories=(role_parent,), extra_denied_paths=(secret_in_ws,),
            )
            self.assertIn('(deny file-write*)', policy_ro)
            self.assertLess(policy_ro.index(f'(deny file-read* file-write* (subpath "{role_parent}"))'),
                            policy_ro.index(f'(allow file-read* (subpath "{ws}"))'))
            self.assertLess(policy_ro.index(f'(allow file-read* (subpath "{ws}"))'),
                            policy_ro.index(f'(deny file-read* file-write* (subpath "{secret_in_ws}"))'))
            self.assertLess(policy_ro.index(f'(deny file-read* file-write* (subpath "{secret_in_ws}"))'),
                            policy_ro.index(f'(allow file-read* file-write* (subpath "{staging}"))'))

            # 真实 macOS sandbox-exec 实测（仅在未嵌套沙箱的宿主环境运行）
            if sys.platform == 'darwin' and Path('/usr/bin/sandbox-exec').is_file():
                import subprocess
                probe_rw_sb = staging / 'rw.sb'
                probe_rw_sb.write_text(build_single_seatbelt_policy(
                    Path('/bin/sh'), staging, workspace=ws, mode=MODE_WORKSPACE_RW,
                    private_directories=(role_parent,), extra_denied_paths=(secret_in_ws,),
                ), encoding='utf-8')
                test_cmd = subprocess.run(
                    ['/usr/bin/sandbox-exec', '-f', str(probe_rw_sb), '/bin/sh', '-c',
                     f'cat "{ws}/allowed.txt" >/dev/null && echo ok > "{ws}/w.txt" && echo s > "{staging}/s.txt"'],
                    capture_output=True, text=True, check=False,
                )
                if 'Operation not permitted' not in test_cmd.stderr or 'sandbox-exec:' not in test_cmd.stderr:
                    self.assertEqual(test_cmd.returncode, 0, test_cmd.stderr)
                    # 工作区内部 extra_denied_paths 与外部路径写入都必须被内核拦截
                    deny_secret = subprocess.run(
                        ['/usr/bin/sandbox-exec', '-f', str(probe_rw_sb), '/bin/cat', str(secret_in_ws)],
                        capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(deny_secret.returncode, 0)
                    deny_outside_write = subprocess.run(
                        ['/usr/bin/sandbox-exec', '-f', str(probe_rw_sb), '/bin/sh', '-c',
                         f'echo bad > "{role_parent}/escape.txt"'],
                        capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(deny_outside_write.returncode, 0)

    def test_codex_driver_structured_only_deadline_validation_and_clamping(self):
        from superagent.drivers.codex_driver import CodexDriver
        with tempfile.TemporaryDirectory() as tmp:
            driver = CodexDriver()
            req_expired = DriverRequest(
                role='intake_assessor', mode=MODE_STRUCTURED_ONLY, model='gpt-6.2-sol', effort='low',
                prompt='hi', schema={'type': 'object'}, workspace=None, output_dir=Path(tmp), deadline=time.monotonic() - 1,
            )
            with self.assertRaises(DriverError) as ctx:
                driver.invoke(req_expired)
            self.assertEqual(ctx.exception.code, 'timeout')

            captured_timeout = {}
            class FakeOuter:
                def __init__(self, *, model, timeout):
                    captured_timeout['value'] = timeout
                def with_execution(self, *_args):
                    return self
                def _execute(self, *_args, **_kwargs):
                    return {'ok': True}, {'total_tokens': 1}
            req_long = DriverRequest(
                role='intake_assessor', mode=MODE_STRUCTURED_ONLY, model='gpt-6.2-sol', effort='low',
                prompt='hi', schema={'type': 'object'}, workspace=None, output_dir=Path(tmp), deadline=time.monotonic() + 300,
            )
            with patch('superagent.drivers.codex_driver.CodexOuterModel', FakeOuter):
                res = driver.invoke(req_long)
            self.assertEqual(captured_timeout['value'], 120)
            self.assertEqual(res['result'], {'ok': True})

    def test_runtime_status_snapshot_reports_dual_cli_zero_api_key(self):
        fake_probes = {
            CODEX_RUNTIME: {'runtime': CODEX_RUNTIME, 'installed': True, 'available': True, 'signed_verified': None, 'models': {'gpt-6.2-sol': 'GPT-6.2 Sol'}},
            AGY_RUNTIME: {'runtime': AGY_RUNTIME, 'installed': True, 'available': True, 'signed_verified': True, 'models': {'gemini-4-neon': 'Gemini 4 Neon'}},
        }
        with patch('superagent.drivers.registry.probe_all_drivers', return_value=fake_probes):
            snap = runtime_status_snapshot([])
        self.assertTrue(snap['zero_api_key_mode'])
        self.assertTrue(snap['codex_cli_available'])
        self.assertTrue(snap['agy_cli_available'])
        self.assertTrue(snap['live_orchestration_enabled'])
        self.assertFalse(snap['supported_backends']['gemini_api_key'])
        self.assertEqual(snap['active_backends'], ['codex_cli', 'agy_cli'])
