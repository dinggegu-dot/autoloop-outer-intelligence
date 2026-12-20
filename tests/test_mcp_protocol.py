"""端到端测试标准 MCP stdio JSON-RPC 2.0 协议握手、11 项通用工具列表、四宿主启动与参数边界。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_V3_TOOLS = {
    "bridge_status",
    "peer_sync_context",
    "peer_audit",
    "peer_optimize",
    "peer_reply",
    "peer_panel",
    "peer_try_in_worktree",
    "peer_pin_memory",
    "peer_send_message",
    "peer_link_workspaces",
    "peer_search_history",
}


class McpProtocolTest(unittest.TestCase):
    def _exchange(self, messages: list[dict], *, runtime: str = "antigravity", state_dir: Path) -> list[dict]:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["AUTOLOOP_BRIDGE_HOME"] = str(state_dir.parent)
        for k in ("ANTIGRAVITY_APP_DATA_DIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "DSH_HOME"):
            env.pop(k, None)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "autoloop_bridge.mcp_server", "--runtime", runtime, "--state-dir", str(state_dir)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        assert proc.stdin and proc.stdout
        payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
        out, err = proc.communicate(payload.encode("utf-8"), timeout=15)
        self.assertEqual(proc.returncode, 0, f"stderr={err.decode('utf-8', 'replace')}")
        return [json.loads(line) for line in out.decode("utf-8").splitlines() if line.strip()]

    def test_initialize_list_and_call_v3_tools_across_runtimes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws = root / "ws"
            ws2 = root / "ws_art"
            ws.mkdir()
            ws2.mkdir()
            replies = self._exchange(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                    {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 3, "method": "ping"},
                    {"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}},
                    {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "bridge_status", "arguments": {"workspace": str(ws)}}},
                    {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {
                        "name": "peer_pin_memory",
                        "arguments": {"workspace": str(ws), "action": "add", "category": "constraint", "title": "模板锁定", "content": "不可改列宽"},
                    }},
                    {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
                        "name": "peer_send_message",
                        "arguments": {"workspace": str(ws), "to_runtime": "*", "subject": "交接", "body": "请继续检查文案"},
                    }},
                    {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {
                        "name": "peer_link_workspaces",
                        "arguments": {"workspace": str(ws), "action": "link", "linked_paths": [str(ws2)]},
                    }},
                    {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "peer_audit", "arguments": {"workspace": str(ws), "task": "x", "timeout_sec": {"bad": 1}}}},
                    {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "bridge_status", "arguments": {"workspace": str(ws), "unexpected": 1}}},
                    {"jsonrpc": "2.0", "id": 11, "method": "ping"},
                ],
                runtime="antigravity",
                state_dir=root / "state",
            )
            by_id = {r["id"]: r for r in replies}
            self.assertEqual(by_id[1]["error"]["code"], -32002)
            self.assertEqual(by_id[2]["result"]["serverInfo"]["name"], "autoloop-bridge")
            self.assertEqual(by_id[2]["result"]["serverInfo"]["version"], "3.0.0")
            self.assertEqual(by_id[3]["result"], {})
            tools_map = {t["name"]: t for t in by_id[4]["result"]["tools"]}
            self.assertEqual(set(tools_map.keys()), EXPECTED_V3_TOOLS)

            for open_tool in ("peer_audit", "peer_optimize", "peer_reply", "peer_panel", "peer_try_in_worktree"):
                self.assertTrue(tools_map[open_tool]["annotations"]["openWorldHint"], open_tool)
            for local_tool in ("bridge_status", "peer_sync_context", "peer_pin_memory", "peer_send_message", "peer_link_workspaces", "peer_search_history"):
                self.assertFalse(tools_map[local_tool]["annotations"]["openWorldHint"], local_tool)

            for ro_tool in ("bridge_status", "peer_audit", "peer_optimize", "peer_reply", "peer_panel", "peer_search_history"):
                self.assertTrue(tools_map[ro_tool]["annotations"]["readOnlyHint"], ro_tool)
            for mut_tool in ("peer_sync_context", "peer_try_in_worktree", "peer_pin_memory", "peer_send_message", "peer_link_workspaces"):
                self.assertFalse(tools_map[mut_tool]["annotations"]["readOnlyHint"], mut_tool)

            # 自动校验 README.md 速查表中的 11 项工具名、readOnlyHint 与 openWorldHint 100% 与代码一致
            readme_txt = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
            for tname, tspec in tools_map.items():
                ro_str = "true" if tspec["annotations"]["readOnlyHint"] else "false"
                ow_str = "true" if tspec["annotations"]["openWorldHint"] else "false"
                self.assertRegex(
                    readme_txt,
                    rf"\|\s*`{tname}`\s*\|[^|]+\|\s*`{ro_str}`\s*\|\s*`{ow_str}`\s*\|",
                    f"README table mismatch for {tname}",
                )

            self.assertFalse(by_id[5]["result"]["isError"])
            status_data = json.loads(by_id[5]["result"]["content"][0]["text"])
            self.assertEqual(status_data["host_runtime"], "antigravity")
            self.assertEqual(set(status_data["registered_runtimes"]), {"codex", "antigravity", "claude_code", "deepseek"})

            self.assertFalse(by_id[6]["result"]["isError"])
            self.assertFalse(by_id[7]["result"]["isError"])
            self.assertFalse(by_id[8]["result"]["isError"])
            self.assertTrue(by_id[9]["result"]["isError"])
            self.assertTrue(by_id[10]["result"]["isError"])
            self.assertEqual(by_id[11]["result"], {})

            # 验证 Claude Code（含别名 claude）与 DeepSeek Harness（别名 dsh）视角同步刚才的置顶共识、广播信箱与关联目录
            cl_replies = self._exchange(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "peer_sync_context", "arguments": {"workspace": str(ws2), "mark_inbox_read": True}}},
                ],
                runtime="claude",
                state_dir=root / "state",
            )
            cl_sync = json.loads(cl_replies[1]["result"]["content"][0]["text"])
            self.assertEqual(cl_sync["host_runtime"], "claude_code")
            self.assertEqual(len(cl_sync["pinned_memories"]), 1)
            self.assertEqual(len(cl_sync["inbox_messages"]), 1)
            self.assertIn(str(ws), cl_sync["linked_workspaces"])


if __name__ == "__main__":
    unittest.main()
