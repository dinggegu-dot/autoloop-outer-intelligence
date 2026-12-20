"""测试 Codex 与 Antigravity 双向本地会话读取器、目录隔离、WAL 安全与脱敏。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from urllib.parse import quote

from autoloop_bridge.config import BridgePaths, redact_secrets
from autoloop_bridge.readers import latest_session_snapshot, list_agy_sessions, list_codex_sessions, search_sessions


def _build_fake_codex_dbs(codex_dir: Path, ws_a: Path, ws_b: Path) -> None:
    codex_dir.mkdir(parents=True, exist_ok=True)
    now = time.time()
    s_db = sqlite3.connect(codex_dir / "state_5.sqlite")
    s_db.execute("PRAGMA journal_mode=WAL;")
    s_db.execute(
        "CREATE TABLE threads (id TEXT PRIMARY KEY, name TEXT, title TEXT, cwd TEXT, updated_at REAL, archived INT, thread_source TEXT)"
    )
    s_db.executemany(
        "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("t-match", "官网与简历优化", "", str(ws_a), now - 30, 0, "user"),
            ("t-sub", "内部子任务", "", str(ws_a), now - 5, 0, "subagent"),
            ("t-other", "私密金融研究", "", str(ws_b), now - 10, 0, "user"),
            ("t-arch", "旧归档聊天", "", str(ws_a), now - 100, 1, "user"),
        ],
    )
    s_db.commit()
    s_db.close()

    h_db = sqlite3.connect(codex_dir / "thread_history_1.sqlite")
    h_db.execute(
        "CREATE TABLE thread_items (thread_id TEXT, item_type TEXT, item_json TEXT, rollout_ordinal INT, created_at_ms INT)"
    )
    items = [
        ("t-match", "userMessage", json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "请帮我检查简历，token 是 sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"}]}), 1, int((now - 60) * 1000)),
        ("t-match", "agentMessage", json.dumps({"type": "agentMessage", "phase": "commentary", "text": "正在思考过程..."}), 2, int((now - 50) * 1000)),
        ("t-match", "agentMessage", json.dumps({"type": "agentMessage", "text": "已完成简历项目结构优化，保留单页 A4 模板。"}), 3, int((now - 30) * 1000)),
        ("t-other", "userMessage", json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "私密交易策略密码"}]}), 1, int((now - 10) * 1000)),
    ]
    h_db.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?, ?)", items)
    h_db.commit()
    h_db.close()


def _build_fake_agy_store(agy_data: Path, agy_cfg: Path, ws_a: Path, ws_b: Path) -> None:
    agy_data.mkdir(parents=True, exist_ok=True)
    (agy_cfg / "projects").mkdir(parents=True, exist_ok=True)

    uri_a = "file://" + quote(str(ws_a))
    uri_b = "file://" + quote(str(ws_b))
    (agy_cfg / "projects" / "proj-a.json").write_text(
        json.dumps({"id": "proj-a", "name": "工作区A", "projectResources": {"resources": [{"folderUri": uri_a}]}}),
        encoding="utf-8",
    )

    db = sqlite3.connect(agy_data / "conversation_summaries.db")
    db.execute("PRAGMA journal_mode=WAL;")
    db.execute(
        """CREATE TABLE conversation_summaries (
            conversation_id TEXT PRIMARY KEY, title TEXT, preview TEXT,
            workspace_uris TEXT, project_id TEXT, last_modified_time TEXT,
            step_count INT, parent_conversation_id TEXT, killed INT
        )"""
    )
    db.executemany(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("agy-1", "AFR 简历四段式重排", "预览", json.dumps([uri_a]), "proj-a", "2026-12-20 08:00:00+00:00", 20, "", 0),
            ("agy-child", "子代理", "预览", json.dumps([uri_a]), "proj-a", "2026-12-20 08:10:00+00:00", 5, "agy-1", 0),
            ("agy-other", "其他私人项目", "预览", json.dumps([uri_b]), "proj-b", "2026-12-20 08:20:00+00:00", 10, "", 0),
        ],
    )
    db.commit()
    db.close()

    brain = agy_data / "brain" / "agy-1"
    logs = brain / ".system_generated" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-20T08:00:01Z", "content": "<USER_REQUEST>\n用方案 A 优化 AFR 简历文案，别泄露 ghp_1234567890ABCDEFGHIJKLMNOP\n</USER_REQUEST>"}),
        json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": "2026-12-20T08:00:05Z", "tool_calls": [{"name": "read_file"}]}),
        json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "created_at": "2026-12-20T08:00:20Z", "content": "已锁定 AFR 方案 A（痛点初衷/核心机制/白板准确度/技术框架）。"}),
    ]
    (logs / "transcript.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (brain / "plan.md").write_text("# 计划\n已完成单页 A4 排版核验。\n", encoding="utf-8")


class ReadersTest(unittest.TestCase):
    def test_redaction(self) -> None:
        raw = "key=sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456 bearer Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc"
        redacted, hits = redact_secrets(raw)
        self.assertGreaterEqual(hits, 2)
        self.assertNotIn("sk-proj-", redacted)
        self.assertNotIn("eyJhbGciOi", redacted)

    def test_codex_and_agy_readers_isolate_workspace_and_redact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ws_a = root / "ws_a"
            ws_b = root / "ws_b"
            ws_a.mkdir()
            ws_b.mkdir()
            paths = BridgePaths.detect(
                home=root,
                codex_dir=root / ".codex",
                agy_data_dir=root / ".gemini/antigravity",
                agy_config_dir=root / ".gemini/config",
                ledger_dir=root / "state",
            )
            _build_fake_codex_dbs(paths.codex_dir, ws_a, ws_b)
            _build_fake_agy_store(paths.agy_data_dir, paths.agy_config_dir, ws_a, ws_b)

            # 1. Codex 目录隔离（不应出现 ws_b、subagent、archived）
            c_list = list_codex_sessions(paths, ws_a)
            self.assertEqual([x["session_id"] for x in c_list], ["t-match"])
            c_snap = latest_session_snapshot(paths, "codex", ws_a)
            self.assertIsNotNone(c_snap)
            assert c_snap is not None
            self.assertEqual(c_snap.message_count, 2)  # 跳过 commentary
            self.assertGreaterEqual(c_snap.redacted_count, 1)
            self.assertNotIn("sk-proj-", c_snap.turns[0].text)

            # 2. AGY 目录隔离与实时 transcript + artifact 读取
            a_list = list_agy_sessions(paths, ws_a)
            self.assertEqual([x["session_id"] for x in a_list], ["agy-1"])
            a_snap = latest_session_snapshot(paths, "antigravity", ws_a)
            self.assertIsNotNone(a_snap)
            assert a_snap is not None
            self.assertEqual(a_snap.message_count, 2)
            self.assertNotIn("ghp_1234567890", a_snap.turns[0].text)
            self.assertEqual(len(a_snap.artifacts), 1)
            self.assertEqual(a_snap.artifacts[0]["name"], "plan.md")

            # 3. 跨端关键词搜索（不应跨项目命中 ws_b 的「私密」）
            hits_ok = search_sessions(paths, ws_a, "方案 A")
            self.assertEqual(len(hits_ok), 1)
            self.assertEqual(hits_ok[0]["runtime"], "antigravity")
            hits_private = search_sessions(paths, ws_a, "私密")
            self.assertEqual(hits_private, [])


if __name__ == "__main__":
    unittest.main()
