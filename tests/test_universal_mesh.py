"""全面测试 Threadline 四引擎读取器/驱动、harnesses.json 零代码扩展、多轮续聊、并发会诊、置顶共识、广播信箱与关联目录组。"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

from unittest import mock

from threadline.config import BridgePaths, CustomHarnessSpec, is_forbidden_path
from threadline.drivers import (
    ClaudeBridgeDriver,
    CodexBridgeDriver,
    CustomCliBridgeDriver,
    DriverInvocationError,
    DriverStatus,
    DshBridgeDriver,
    PeerRunResult,
)
from threadline.readers import latest_session_snapshot, search_sessions
from threadline.service import BridgeService


class _StatefulMockDriver:
    """支持模拟多轮 session_id 续聊与可控异常的测试驱动。"""

    def __init__(self, runtime: str, label: str, responses: list[dict], *, fail_with: DriverInvocationError | None = None):
        self.runtime = runtime
        self.label = label
        self.responses = list(responses)
        self.fail_with = fail_with
        self.calls: list[dict] = []

    def probe(self) -> DriverStatus:
        return DriverStatus(
            runtime=self.runtime,
            label=self.label,
            installed=True,
            available=True,
            executable=f"/fake/{self.runtime}",
            signed_verified=None,
            auth_detected=True,
            model_discovery="mock",
            sandbox_strategy="mock",
            default_model=f"{self.runtime}-m1",
            models=[f"{self.runtime}-m1"],
            capabilities={"session_read": True, "native_resume": True, "structured_schema": True, "ro_sandbox": True, "rw_sandbox": True},
            hint="ok",
        )

    def invoke(self, **kwargs) -> PeerRunResult:
        self.calls.append(kwargs)
        if self.fail_with is not None:
            raise self.fail_with
        idx = min(len(self.calls) - 1, len(self.responses) - 1)
        payload = self.responses[idx]
        resume_id = kwargs.get("resume_session_id") or ""
        sid = resume_id or f"sess-{self.runtime}-100"
        return PeerRunResult(
            runtime=self.runtime,
            model=kwargs.get("model") or f"{self.runtime}-m1",
            sandbox_mode=kwargs.get("sandbox", "read-only"),
            session_id=sid,
            structured=payload,
            raw_text=json.dumps(payload, ensure_ascii=False),
            evidence=[{"tool": "read_file", "path": "core.py"}],
            duration_ms=25,
            resumed_from=resume_id,
        )


class UniversalMeshTest(unittest.TestCase):
    def test_cross_harness_credential_files_strictly_forbidden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            for rel in (
                ".claude.json",
                ".claude/settings.json",
                ".claude/.credentials.json",
                ".dsh/.credentials.yaml",
                ".codex/auth.json",
                ".ssh/id_ed25519",
            ):
                target = home / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("secret", encoding="utf-8")
                self.assertTrue(is_forbidden_path(target, home=home), rel)

    def test_claude_dsh_and_custom_readers_with_chinese_paths_and_zstd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws_cn = root / "中文项目_艺术"
            ws_other = root / "私密目录"
            ws_cn.mkdir()
            ws_other.mkdir()

            custom_sess_dir = root / ".gemini-cli/sessions"
            custom_sess_dir.mkdir(parents=True)
            fake_custom_exe = root / "fake_gemini.py"
            fake_custom_exe.write_text(
                "#!/usr/bin/env python3\nimport json, sys\n_ = sys.stdin.read()\n"
                "print(json.dumps({'verdict':'pass','summary':'custom ok','findings':[],'verified_files':[],'next_step':'done'}))\n",
                encoding="utf-8",
            )
            fake_custom_exe.chmod(0o700)

            harnesses_file = root / "state/harnesses.json"
            harnesses_file.parent.mkdir(parents=True, exist_ok=True)
            harnesses_file.write_text(
                json.dumps({
                    "harnesses": [
                        {
                            "id": "gemini_cli",
                            "label": "Gemini CLI Custom",
                            "executable": str(fake_custom_exe),
                            "ro_args": ["-p"],
                            "resume_flag": "--resume",
                            "prompt_via": "stdin",
                            "sessions_jsonl_dir": str(custom_sess_dir),
                        }
                    ]
                }),
                encoding="utf-8",
            )

            paths = BridgePaths.detect(
                home=root,
                claude_dir=root / ".claude",
                dsh_dir=root / ".dsh",
                ledger_dir=root / "state",
                custom_harnesses_file=harnesses_file,
            )

            # 1. Claude Code JSONL（文件夹 slug 中中文被替换为 -，依赖事件内真实 cwd 匹配）
            cl_proj = paths.claude_dir / "projects" / "-Users-test-----"
            cl_proj.mkdir(parents=True)
            (cl_proj / "cl-sess-1.jsonl").write_text(
                "\n".join([
                    json.dumps({"type": "user", "isSidechain": False, "cwd": str(ws_cn), "sessionId": "cl-sess-1", "timestamp": "2026-12-20T09:00:00Z", "message": {"role": "user", "content": [{"type": "text", "text": "帮我重构 AFR 白板密钥 sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"}]}}),
                    json.dumps({"type": "assistant", "isSidechain": False, "cwd": str(ws_cn), "sessionId": "cl-sess-1", "timestamp": "2026-12-20T09:00:10Z", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "skip"}, {"type": "text", "text": "已完成白板卡片自动防重叠排版。"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            # Sidechain 子会话不应混入顶层列表
            (cl_proj / "cl-side.jsonl").write_text(
                json.dumps({"type": "user", "isSidechain": True, "cwd": str(ws_cn), "sessionId": "cl-side", "message": {"role": "user", "content": "sub"}}) + "\n",
                encoding="utf-8",
            )

            cl_snap = latest_session_snapshot(paths, "claude_code", ws_cn)
            self.assertIsNotNone(cl_snap)
            assert cl_snap is not None
            self.assertEqual(cl_snap.session_id, "cl-sess-1")
            self.assertEqual(cl_snap.message_count, 2)
            self.assertNotIn("sk-ant-", cl_snap.turns[0].text)
            self.assertIn("防重叠排版", cl_snap.turns[1].text)

            # 2. DeepSeek Harness 会话（同时验证明文 JSONL 与 Node 多帧 Zstd 解压）
            dsh_s1 = paths.dsh_dir / "sessions" / "--cn-slug--" / "session-dsh-001"
            dsh_s1.mkdir(parents=True)
            dsh_events = [
                json.dumps({"type": "session", "id": "session-dsh-001", "cwd": str(ws_cn), "createdAt": int(time.time() * 1000), "delegationDepth": 0}),
                json.dumps({"type": "session/title", "time": int(time.time() * 1000), "data": {"title": "DSH 产业链推理评估"}}),
                json.dumps({"type": "user/message", "time": int(time.time() * 1000), "data": {"content": [{"type": "text", "text": "检查 DSH 与 Codex 协同逻辑"}]}}),
                json.dumps({"type": "assistant/message", "time": int(time.time() * 1000), "data": {"message": {"role": "assistant", "content": [{"type": "reasoning", "text": "hidden"}, {"type": "text", "text": "DSH 已输出完整推理链结论。"}]}}}),
            ]
            node_bin = shutil.which("node") or str(Path.home() / ".local/node-v22.23.2-darwin-arm64/bin/node")
            wrote_zstd = False
            if Path(node_bin).is_file():
                js = (
                    'const fs=require("node:fs"),zlib=require("node:zlib");'
                    'if(typeof zlib.zstdCompressSync!=="function")process.exit(2);'
                    'const lines=JSON.parse(process.argv[2]);'
                    'const bufs=lines.map(l=>zlib.zstdCompressSync(Buffer.from(l+"\\n","utf8")));'
                    'fs.writeFileSync(process.argv[1],Buffer.concat(bufs));'
                )
                r = subprocess.run([node_bin, "-e", js, str(dsh_s1 / "session.v4.jsonl.zstd"), json.dumps(dsh_events)], check=False)
                wrote_zstd = r.returncode == 0
            if not wrote_zstd:
                (dsh_s1 / "session.jsonl").write_text("\n".join(dsh_events) + "\n", encoding="utf-8")

            dsh_snap = latest_session_snapshot(paths, "deepseek", ws_cn)
            self.assertIsNotNone(dsh_snap)
            assert dsh_snap is not None
            self.assertEqual(dsh_snap.title, "DSH 产业链推理评估")
            self.assertEqual(dsh_snap.message_count, 2)
            self.assertIn("完整推理链结论", dsh_snap.turns[1].text)

            # 3. 自定义 harnesses.json JSONL 会话读取与跨 5 引擎统一检索
            (custom_sess_dir / "gem-1.jsonl").write_text(
                "\n".join([
                    json.dumps({"session_id": "gem-1", "cwd": str(ws_cn), "title": "Gemini 自定义桥接测试", "role": "user", "content": "测试通用扩展协议"}),
                    json.dumps({"session_id": "gem-1", "cwd": str(ws_cn), "role": "assistant", "content": "自定义引擎接入成功。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            all_hits = search_sessions(paths, ws_cn, "排版", runtime="all")
            self.assertEqual(all_hits[0]["runtime"], "claude_code")
            gem_hits = search_sessions(paths, ws_cn, "通用扩展协议", runtime="gemini_cli")
            self.assertEqual(len(gem_hits), 1)

    def test_mock_cli_resume_for_codex_claude_and_dsh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws = root / "ws"
            ws.mkdir()
            paths = BridgePaths.detect(home=root, ledger_dir=root / "state")

            # 1. 验证 Codex exec resume 参数拼装
            fake_codex = root / "fake_codex.py"
            fake_codex.write_text(
                "#!/usr/bin/env python3\nimport json, sys\n"
                "assert 'resume' in sys.argv and 'th-prev-1' in sys.argv, sys.argv\n"
                "out_p = sys.argv[sys.argv.index('-o') + 1]\n"
                "open(out_p, 'w').write(json.dumps({'resolution_status':'resolved','reply':'codex resumed ok','remaining_items':[],'verified_files':[],'next_step':'done'}))\n",
                encoding="utf-8",
            )
            fake_codex.chmod(0o700)
            cd = CodexBridgeDriver(paths, executable=fake_codex)
            r_codex = cd.invoke(workspace=ws, prompt="follow up", schema={"type": "object"}, resume_session_id="th-prev-1")
            self.assertEqual(r_codex.resumed_from, "th-prev-1")
            self.assertEqual(r_codex.structured["resolution_status"], "resolved")

            # 2. 验证 Claude Code -p -r <session_id> 与 JSON 包解析
            fake_claude = root / "fake_claude.py"
            fake_claude.write_text(
                "#!/usr/bin/env python3\nimport json, sys\n"
                "_ = sys.stdin.read()\n"
                "assert '-r' in sys.argv and 'cl-prev-9' in sys.argv, sys.argv\n"
                "print(json.dumps({'is_error':False,'session_id':'cl-prev-9','result':'```json\\n{\"resolution_status\":\"resolved\",\"reply\":\"claude resumed\"}\\n```'}))\n",
                encoding="utf-8",
            )
            fake_claude.chmod(0o700)
            cld = ClaudeBridgeDriver(paths, executable=fake_claude, skip_sandbox=True)
            r_cl = cld.invoke(workspace=ws, prompt="follow up", schema={"type": "object"}, resume_session_id="cl-prev-9")
            self.assertEqual(r_cl.resumed_from, "cl-prev-9")
            self.assertEqual(r_cl.structured["reply"], "claude resumed")

            # 3. 验证 DeepSeek Harness --session-id <id> 与 NDJSON final 事件解析
            fake_dsh = root / "fake_dsh.py"
            fake_dsh.write_text(
                "#!/usr/bin/env python3\nimport json, sys\n"
                "_ = sys.stdin.read()\n"
                "assert '--session-id' in sys.argv and 'session-prev-7' in sys.argv, sys.argv\n"
                "print(json.dumps({'type':'session','sessionId':'session-prev-7'}))\n"
                "print(json.dumps({'type':'final','sessionId':'session-prev-7','reason':{'kind':'complete'},'text':'{\"resolution_status\":\"resolved\",\"reply\":\"dsh resumed\"}'}))\n",
                encoding="utf-8",
            )
            fake_dsh.chmod(0o700)
            dd = DshBridgeDriver(paths, executable=fake_dsh)
            r_dsh = dd.invoke(workspace=ws, prompt="follow up", schema={"type": "object"}, resume_session_id="session-prev-7")
            self.assertEqual(r_dsh.resumed_from, "session-prev-7")
            self.assertEqual(r_dsh.structured["reply"], "dsh resumed")

    def test_multi_turn_reply_parallel_panel_pinboard_inbox_and_workspace_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws_career = root / "职业规划"
            ws_art = root / "艺术"
            ws_career.mkdir()
            ws_art.mkdir()
            paths = BridgePaths.detect(home=root, ledger_dir=root / "state")

            codex_drv = _StatefulMockDriver(
                "codex",
                "OpenAI Codex",
                [
                    {
                        "verdict": "needs_revision",
                        "summary": "发现 1 处硬伤",
                        "findings": [{"severity": "P0", "location": "resume.py:42", "issue": "列宽溢出", "suggestion": "锁 178pt"}],
                        "verified_files": ["resume.py"],
                        "next_step": "改回 178pt",
                    },
                    {
                        "resolution_status": "resolved",
                        "reply": "已核验 resume.py 恢复 178pt，审计通过",
                        "remaining_items": [],
                        "verified_files": ["resume.py"],
                        "next_step": "可导出 PDF",
                    },
                    {
                        "verdict": "needs_revision",
                        "summary": "会诊盲审发现 resume.py 间距细节",
                        "findings": [{"severity": "P2", "location": "resume.py:88", "issue": "段距略紧", "suggestion": "加 1pt"}],
                        "verified_files": ["resume.py"],
                        "next_step": "微调段距",
                    },
                ],
            )
            claude_drv = _StatefulMockDriver(
                "claude_code",
                "Anthropic Claude Code",
                [
                    {
                        "verdict": "needs_revision",
                        "summary": "Claude 同样发现 resume.py 排版风险",
                        "findings": [{"severity": "P1", "location": "resume.py:50", "issue": "文案略长", "suggestion": "压缩到 4 句"}],
                        "verified_files": ["resume.py"],
                        "next_step": "精简文案",
                    }
                ],
            )
            # 模拟第 3 个参会引擎临时网关 503，验证 peer_panel 单端故障隔离不崩全局
            dsh_drv = _StatefulMockDriver(
                "deepseek",
                "DeepSeek Harness",
                [],
                fail_with=DriverInvocationError("provider_error", "503 temporary gateway unavailable"),
            )
            agy_drv = _StatefulMockDriver(
                "antigravity",
                "Google Antigravity",
                [
                    {
                        "resolution_status": "resolved",
                        "reply": "AGY 收到 Codex 反向确认",
                        "remaining_items": [],
                        "verified_files": [],
                        "next_step": "结束",
                    }
                ],
            )
            drivers = {
                "codex": codex_drv,
                "antigravity": agy_drv,
                "claude_code": claude_drv,
                "deepseek": dsh_drv,
            }

            svc_agy = BridgeService(host_runtime="antigravity", paths=paths, drivers=drivers)
            svc_codex = BridgeService(host_runtime="codex", paths=paths, drivers=drivers)
            svc_claude = BridgeService(host_runtime="claude", paths=paths, drivers=drivers)

            # 1. 绑定「职业规划」与「艺术」平行目录
            link_res = svc_agy.peer_link_workspaces(ws_career, action="link", linked_paths=[str(ws_art)])
            self.assertEqual(link_res["linked_workspaces"], [str(ws_art)])

            # 2. 在 Claude Code 置顶一条硬约束，验证 AGY 在「职业规划」呼叫 Codex 时自动注入提示词
            pin_res = svc_claude.peer_pin_memory(
                ws_art,
                action="add",
                category="constraint",
                title="校版模板锁定",
                content="绝对禁止修改 AC[3]=178pt 列宽",
            )
            self.assertTrue(pin_res["pin"]["id"].startswith("pin-"))

            # 3. 第 1 轮审计 + 第 2 轮 peer_reply 原会话连续复核 + 切去 Codex 窗口第 3 轮反向回话
            r1 = svc_agy.peer_audit(ws_career, "审计简历生成脚本", target_runtime="codex")
            self.assertIn("178pt", codex_drv.calls[0]["prompt"])  # 置顶共识跨目录自动带入！
            self.assertEqual(r1["round_index"], 1)

            r2 = svc_agy.peer_reply(ws_career, r1["exchange_id"], "已锁回 178pt，请在同一会话复核")
            self.assertEqual(r2["round_index"], 2)
            self.assertTrue(r2["native_session_resumed"])
            self.assertEqual(r2["resumed_from_session"], "sess-codex-100")
            self.assertEqual(r2["dialogue"]["resolution_status"], "resolved")

            # 用户切到 Codex 窗口对 r2 调用 peer_reply，应自动反向路由给原发起方 antigravity
            r3 = svc_codex.peer_reply(ws_art, r2["exchange_id"], "我这边核验完毕，还需补单测吗？")
            self.assertEqual(r3["round_index"], 3)
            self.assertEqual(r3["replied_by"], "antigravity")

            # 即使提示窗口达到上限，仍从真实父轮次继续。
            parent = svc_agy.ledger.record(
                workspace=ws_career, kind="reply", source_runtime="antigravity",
                target_runtime="codex", task="long chain", response={}, round_index=13,
            )
            follow = svc_agy.peer_reply(ws_career, parent["id"], "复核下一轮")
            self.assertEqual(follow["round_index"], 14)
            self.assertEqual(svc_agy.ledger.get(follow["exchange_id"])["round_index"], 14)

            # 4. 并发多端会诊 peer_panel（Codex + Claude 成功汇总共识热点 resume.py，DSH 503 被优雅隔离）
            panel = svc_agy.peer_panel(
                ws_career,
                "多引擎并发盲审 resume.py",
                mode="audit",
                target_runtimes=["codex", "claude", "dsh"],
            )
            self.assertEqual(panel["synthesis"]["succeeded_runtimes"], ["codex", "claude_code"])
            self.assertEqual(len(panel["synthesis"]["failed_runtimes"]), 1)
            self.assertEqual(panel["synthesis"]["failed_runtimes"][0]["runtime"], "deepseek")
            self.assertIn("resume.py", panel["synthesis"]["consensus_hotspot_files"])

            # 5. 广播交接信箱（*）：Codex 已读后，Claude Code 仍保持未读直到自己同步
            svc_agy.peer_send_message(ws_career, "AFR 方案 A 已定稿，请各自同步", to_runtime="*", subject="定稿通知")
            sync_codex = svc_codex.peer_sync_context(ws_art, mark_inbox_read=True)
            self.assertEqual(len(sync_codex["inbox_messages"]), 1)
            # Codex 再次同步时已无未读
            self.assertEqual(len(svc_codex.peer_sync_context(ws_art, mark_inbox_read=True)["inbox_messages"]), 0)
            # Claude Code 同步时依然能收到这条未读广播！
            sync_claude = svc_claude.peer_sync_context(ws_art, mark_inbox_read=True)
            self.assertEqual(len(sync_claude["inbox_messages"]), 1)

            from concurrent.futures import ThreadPoolExecutor
            svc_agy.peer_send_message(ws_career, "同时签收", to_runtime="*")
            def read(runtime):
                return svc_agy.ledger.inbox_for_runtime(ws_career, runtime, mark_read=True)
            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual([len(x) for x in pool.map(read, ["codex", "claude_code"])], [1, 1])
            for runtime in ("codex", "claude_code"):
                self.assertEqual(read(runtime), [])

    def test_security_hardening_for_audit_findings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws_a = root / "proj_a"
            ws_b = root / "proj_b"
            ws_a.mkdir()
            ws_b.mkdir()
            ext_img = root / "shot.png"
            ext_img.write_bytes(b"png")
            fake_exe = root / "fake_cli.py"
            fake_exe.write_text("#!/usr/bin/env python3\nprint('{\"summary\":\"ok\"}')\n", encoding="utf-8")
            fake_exe.chmod(0o700)

            paths = BridgePaths.detect(home=root, ledger_dir=root / "state")

            # 1. P0-1: 自定义引擎在非 macOS 或缺少 sandbox-exec 时必须 fail-closed（probe=False 且 invoke 抛异常）
            spec = CustomHarnessSpec(id="my_cli", label="My CLI", executable=str(fake_exe))
            custom_drv = CustomCliBridgeDriver(paths, spec, skip_sandbox=False)
            with mock.patch("threadline.drivers.sys.platform", "linux"):
                self.assertFalse(custom_drv.probe().available)
                with self.assertRaises(DriverInvocationError) as ctx1:
                    custom_drv.invoke(workspace=ws_a, prompt="hi", schema={"type": "object"})
                self.assertEqual(ctx1.exception.code, "sandbox_unavailable")
            with mock.patch("threadline.drivers._SANDBOX_EXEC", root / "missing-sb"):
                self.assertFalse(custom_drv.probe().available)
                with self.assertRaises(DriverInvocationError) as ctx2:
                    custom_drv.invoke(workspace=ws_a, prompt="hi", schema={"type": "object"})
                self.assertEqual(ctx2.exception.code, "sandbox_unavailable")

            # 2. P1-5: DshBridgeDriver 对不支持的截图、model 覆盖与工作区外只读路径显式报错而非静默丢弃
            dsh_real = DshBridgeDriver(paths, executable=fake_exe)
            with self.assertRaises(DriverInvocationError) as d1:
                dsh_real.invoke(workspace=ws_a, prompt="p", schema={}, image_paths=(ext_img,))
            self.assertEqual(d1.exception.code, "unsupported_capability")
            with self.assertRaises(DriverInvocationError) as d2:
                dsh_real.invoke(workspace=ws_a, prompt="p", schema={}, model="custom-m")
            self.assertEqual(d2.exception.code, "unsupported_capability")
            with self.assertRaises(DriverInvocationError) as d3:
                dsh_real.invoke(workspace=ws_a, prompt="p", schema={}, sandbox="read-only", extra_read_paths=(ws_b,))
            self.assertEqual(d3.exception.code, "unsupported_capability")

            # 3. P0-2 & P1-7 & P1-6: 跨项目越权拒绝、置顶 add 围栏与 constraint 优先排序、会诊盲审冻结与宿主排除
            codex_m = _StatefulMockDriver(
                "codex",
                "Codex",
                [{"verdict": "pass", "summary": "ok", "findings": [], "verified_files": [], "next_step": "ok"}],
            )
            claude_m = _StatefulMockDriver(
                "claude_code",
                "Claude",
                [{"verdict": "pass", "summary": "ok2", "findings": [], "verified_files": [], "next_step": "ok"}],
            )
            agy_m = _StatefulMockDriver("antigravity", "AGY", [{"verdict": "pass"}])
            dsh_m = _StatefulMockDriver("deepseek", "DSH", [{"verdict": "pass", "summary": "ok3", "findings": [], "verified_files": [], "next_step": "ok"}])
            svc = BridgeService(
                host_runtime="antigravity",
                paths=paths,
                drivers={"codex": codex_m, "antigravity": agy_m, "claude_code": claude_m, "deepseek": dsh_m},
            )

            # 在 proj_a 创建审计与置顶，然后从隔离项目 proj_b 尝试 peer_reply / remove 必须被拒绝
            aud_a = svc.peer_audit(ws_a, "审计项目A", target_runtime="codex")
            pin_note = svc.peer_pin_memory(ws_a, action="add", category="note", title="普通备注", content="先写的 note")
            pin_con = svc.peer_pin_memory(ws_a, action="add", category="constraint", title="最高红线", content="后写的硬约束")
            # add 返回值必须带围栏
            self.assertIn("<peer_context_evidence>", pin_con["pin"]["title_evidence"])
            self.assertIn("<peer_context_evidence>", pin_con["pin"]["content_evidence"])
            # list 时 constraint 必须排在 note 前面
            listed_pins = svc.peer_pin_memory(ws_a, action="list")["pins"]
            self.assertEqual(listed_pins[0]["category"], "constraint")
            self.assertEqual(listed_pins[1]["category"], "note")

            with self.assertRaises(ValueError):
                svc.peer_reply(ws_b, aud_a["exchange_id"], "企图从项目B越权读取项目A历史链")
            with self.assertRaises(ValueError):
                svc.peer_pin_memory(ws_b, action="remove", pin_id=pin_note["pin"]["id"])

            # peer_panel 包含宿主自身必须拒绝；正常并发盲审时两个对端拿到的 prompt 上下文快照完全一致（互不污染）
            with self.assertRaises(ValueError):
                svc.peer_panel(ws_a, "非法包含宿主自身", target_runtimes=["antigravity", "codex"])
            svc.peer_panel(ws_a, "合法盲审", target_runtimes=["codex", "claude_code"])
            # 两个对端收到的 <peer_context_evidence> 块必须逐字相等
            c_ev = codex_m.calls[-1]["prompt"].split("<peer_context_evidence>", 1)[1]
            cl_ev = claude_m.calls[-1]["prompt"].split("<peer_context_evidence>", 1)[1]
            self.assertEqual(c_ev, cl_ev)

            # 4. 嵌套独立 Git 子仓库全链路隔离测试（会话同步 + 历史检索 + 跨端提示词 + 账本授权；显式绑定后恢复联通）
            nested = ws_a / "nested_repo"
            nested.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=str(nested), check=True)
            cl_nested_dir = paths.claude_dir / "projects" / "-nested-"
            cl_nested_dir.mkdir(parents=True, exist_ok=True)
            (cl_nested_dir / "cl-nested-secret.jsonl").write_text(
                json.dumps({
                    "type": "user",
                    "isSidechain": False,
                    "cwd": str(nested),
                    "sessionId": "cl-nested-secret",
                    "timestamp": "2026-12-20T10:00:00Z",
                    "message": {"role": "user", "content": "嵌套独立子仓库绝密上下文 NESTED_SECRET_WORD"},
                }) + "\n",
                encoding="utf-8",
            )
            # 未绑定前：父目录 ws_a 同步（即使传 extra_read_paths 指向子仓库文件或目录）、检索及发起审计提示词均严禁混入 nested_repo 会话
            nested_file = nested / "note.md"
            nested_file.write_text("hi\n", encoding="utf-8")
            self.assertIsNone(svc.peer_sync_context(ws_a, from_runtime="claude_code")["peer_session"])
            self.assertIsNone(
                svc.peer_sync_context(ws_a, from_runtime="claude_code", extra_read_paths=[str(nested_file)])["peer_session"]
            )
            self.assertIsNone(
                svc.peer_sync_context(ws_a, from_runtime="claude_code", extra_read_paths=[str(nested)])["peer_session"]
            )
            self.assertEqual(svc.peer_search_history(ws_a, "NESTED_SECRET_WORD")["session_hits"], [])
            svc_from_claude = BridgeService(
                host_runtime="claude_code",
                paths=paths,
                drivers={"codex": codex_m, "antigravity": agy_m, "claude_code": claude_m, "deepseek": dsh_m},
            )
            svc_from_claude.peer_audit(ws_a, "父目录发起审计", target_runtime="codex")
            self.assertNotIn("NESTED_SECRET_WORD", codex_m.calls[-1]["prompt"])

            aud_nested = svc.peer_audit(nested, "独立嵌套子仓库审计", target_runtime="codex")
            pin_nested = svc.peer_pin_memory(nested, action="add", category="constraint", title="嵌套子仓红线", content="独立项目")
            with self.assertRaises(ValueError):
                svc.peer_reply(ws_a, aud_nested["exchange_id"], "父目录企图越权访问未绑定的嵌套独立子仓库")
            with self.assertRaises(ValueError):
                svc.peer_pin_memory(ws_a, action="remove", pin_id=pin_nested["pin"]["id"])

            # 显式绑定 nested 后应可正常同步与检索，测完解绑保持后续断言独立
            svc.peer_link_workspaces(ws_a, action="link", linked_paths=[str(nested)])
            self.assertEqual(len(svc.peer_search_history(ws_a, "NESTED_SECRET_WORD")["session_hits"]), 1)
            svc.peer_link_workspaces(ws_a, action="unlink", linked_paths=[str(nested)])

            # 5. 大量跨项目记录防挤占测试：在 proj_b 插入 310 条新硬约束后，proj_a 原有置顶仍能被完整列出且不丢失
            for idx in range(310):
                svc.ledger.add_pin(ws_b, title=f"B-{idx}", content="other", author_runtime="codex", category="constraint")
            pins_a_after = svc.peer_pin_memory(ws_a, action="list")
            self.assertEqual(pins_a_after["total_active_pins"], 2)
            self.assertEqual(len(pins_a_after["pins"]), 2)

            # 6. 绑定了外部关联目录时，未传外部 focus_files 的情况下仍可正常调用 DeepSeek（隐式关联目录不触发 extra_read_dirs 报错）
            svc.peer_link_workspaces(ws_a, action="link", linked_paths=[str(ws_b)])
            dsh_ok_script = root / "fake_dsh_ok.py"
            dsh_ok_script.write_text(
                "#!/usr/bin/env python3\nimport json, sys\n_ = sys.stdin.read()\n"
                "print(json.dumps({'type':'session','sessionId':'s-1'}))\n"
                "print(json.dumps({'type':'final','sessionId':'s-1','reason':{'kind':'complete'},'text':'{\"verdict\":\"pass\",\"summary\":\"ok\",\"findings\":[],\"verified_files\":[],\"next_step\":\"done\"}'}))\n",
                encoding="utf-8",
            )
            dsh_ok_script.chmod(0o700)
            svc_real_dsh = BridgeService(
                host_runtime="antigravity",
                paths=paths,
                drivers={"codex": codex_m, "antigravity": agy_m, "claude_code": claude_m, "deepseek": DshBridgeDriver(paths, executable=dsh_ok_script)},
            )
            dsh_aud = svc_real_dsh.peer_audit(ws_a, "无外部 focus_files 调用 DSH", target_runtime="deepseek")
            self.assertEqual(dsh_aud["report"]["verdict"], "pass")


if __name__ == "__main__":
    unittest.main()
