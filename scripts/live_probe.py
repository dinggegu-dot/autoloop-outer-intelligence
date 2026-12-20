#!/usr/bin/env python3
"""Autoloop v3 实机多端探针：验证本机四引擎状态探测、跨软件首轮只读审计 + 原生会话第 2 轮连续追问复核（peer_reply）。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from autoloop_bridge.service import BridgeService


def main() -> int:
    parser = argparse.ArgumentParser(description="Autoloop v3 本机多软件实机联调探针")
    parser.add_argument("--workspace", default=str(REPO_ROOT))
    parser.add_argument("--mode", choices=("status", "roundtrip", "panel"), default="roundtrip")
    parser.add_argument("--host", default="antigravity")
    parser.add_argument("--target", default="codex")
    args = parser.parse_args()

    ws = Path(args.workspace).expanduser().resolve()
    svc = BridgeService(host_runtime=args.host)

    if args.mode == "status":
        print(json.dumps(svc.bridge_status(ws), ensure_ascii=False, indent=2))
        return 0

    if args.mode == "panel":
        res = svc.peer_panel(
            ws,
            "核查 Autoloop v3 的 11 项 MCP 工具契约与多引擎安全沙箱边界是否严谨一致。",
            mode="audit",
            focus_files=[str(REPO_ROOT / "autoloop_bridge" / "mcp_server.py"), str(REPO_ROOT / "README.md")],
            timeout_sec=150,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    print(f"=== [Round 1] {args.host} -> {args.target} 只读独立审计 ===")
    r1 = svc.peer_audit(
        ws,
        "请核查 README.md 与 autoloop_bridge/mcp_server.py 中 v3.0 的 11 个工具定义、四引擎边界与安全注解是否完全一致。",
        focus_files=[str(REPO_ROOT / "README.md"), str(REPO_ROOT / "autoloop_bridge" / "mcp_server.py")],
        target_runtime=args.target,
        timeout_sec=150,
    )
    print(json.dumps(r1, ensure_ascii=False, indent=2))

    print(f"\n=== [Round 2] {args.host} -> {args.target} 原生续聊追问（peer_reply -> {r1['exchange_id']}） ===")
    r2 = svc.peer_reply(
        ws,
        r1["exchange_id"],
        "请确认刚才第 1 轮审计中你读取过的工具总数是否为 11 个，并检查 peer_reply 与 peer_panel 的 openWorldHint 是否均为 true。",
        timeout_sec=120,
    )
    print(json.dumps(r2, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
