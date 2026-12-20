"""Autoloop v3 通用命令行入口：在终端检查多软件状态、同步进度、多轮追问、并发会诊、管理共识板或启动 MCP。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import normalize_runtime
from .config import BridgePaths
from .mcp_server import main as mcp_main
from .service import BridgeService


def _print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="autoloop-bridge",
        description="Autoloop v3 — 多软件通用原生直连协同总线（Codex / Antigravity / Claude Code / DeepSeek Harness / 自定义）",
    )
    parser.add_argument("--runtime", default="antigravity", help="当前宿主视角（默认 antigravity，支持 codex / claude_code / deepseek 等）")
    parser.add_argument("--state-dir", default=None, help="可选，覆盖共享账本目录")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="查看全部已接入软件状态、模型、关联目录及最新进度")
    p_status.add_argument("--workspace", default=".", help="目标项目目录")

    p_sync = sub.add_parser("sync", help="免前置交接词拉取单端或全网（--from all）最新进度、共识板与收件箱")
    p_sync.add_argument("--workspace", default=".", help="目标项目目录")
    p_sync.add_argument("--from", dest="from_runtime", default=None, help="指定来源软件或 all")
    p_sync.add_argument("--extra", action="append", default=[], help="附加只读路径（可重复）")
    p_sync.add_argument("--turns", type=int, default=8)

    p_audit = sub.add_parser("audit", help="呼叫指定对端软件只读沙箱执行独立审计")
    p_audit.add_argument("task", help="审计请求描述")
    p_audit.add_argument("--workspace", default=".")
    p_audit.add_argument("--focus", action="append", default=[], help="重点文件/目录/截图路径")
    p_audit.add_argument("--criteria", default="")
    p_audit.add_argument("--target", default=None, help="目标软件（如 codex / antigravity / claude_code / deepseek）")
    p_audit.add_argument("--model", default=None)
    p_audit.add_argument("--timeout", type=int, default=180)

    p_opt = sub.add_parser("optimize", help="不满意当前产出时，呼叫对端只读沙箱输出优化方案")
    p_opt.add_argument("task", help="优化目标描述")
    p_opt.add_argument("--workspace", default=".")
    p_opt.add_argument("--dissatisfaction", default="", help="当前不满意的具体点")
    p_opt.add_argument("--focus", action="append", default=[], help="相关文件/目录/截图路径")
    p_opt.add_argument("--target", default=None)
    p_opt.add_argument("--model", default=None)
    p_opt.add_argument("--timeout", type=int, default=180)

    p_reply = sub.add_parser("reply", help="基于 exchange_id 与对端原会话进行多轮追问或改后复核")
    p_reply.add_argument("exchange_id", help="上一轮账本 ID（ex-xxxx）")
    p_reply.add_argument("message", help="本轮追问或修改说明")
    p_reply.add_argument("--workspace", default=".")
    p_reply.add_argument("--focus", action="append", default=[])
    p_reply.add_argument("--target", default=None)
    p_reply.add_argument("--model", default=None)
    p_reply.add_argument("--timeout", type=int, default=180)

    p_panel = sub.add_parser("panel", help="并发召集多个已就绪 AI 软件独立盲审或方案会诊")
    p_panel.add_argument("task", help="会诊请求描述")
    p_panel.add_argument("--workspace", default=".")
    p_panel.add_argument("--mode", choices=("audit", "optimize"), default="audit")
    p_panel.add_argument("--target", action="append", default=[], help="参会软件（可重复；不传则自动召集全部可用对端）")
    p_panel.add_argument("--focus", action="append", default=[])
    p_panel.add_argument("--criteria", default="")
    p_panel.add_argument("--dissatisfaction", default="")
    p_panel.add_argument("--timeout", type=int, default=180)

    p_wt = sub.add_parser("try-worktree", help="让对端软件在零拷贝隔离 Git Worktree 中试改一版")
    p_wt.add_argument("task", help="试改任务描述")
    p_wt.add_argument("--workspace", default=".")
    p_wt.add_argument("--target", default=None)
    p_wt.add_argument("--model", default=None)
    p_wt.add_argument("--timeout", type=int, default=240)

    p_pin = sub.add_parser("pin", help="管理跨所有软件共享的项目置顶硬约束与决策板")
    p_pin.add_argument("--workspace", default=".")
    p_pin.add_argument("--action", choices=("add", "list", "remove"), default="list")
    p_pin.add_argument("--category", choices=("constraint", "decision", "milestone", "note"), default="decision")
    p_pin.add_argument("--title", default="")
    p_pin.add_argument("--content", default="")
    p_pin.add_argument("--id", dest="pin_id", default="")

    p_msg = sub.add_parser("send", help="向指定软件或全体软件（*）投递跨端交接信箱消息")
    p_msg.add_argument("body", help="交接消息正文")
    p_msg.add_argument("--workspace", default=".")
    p_msg.add_argument("--to", dest="to_runtime", default="*")
    p_msg.add_argument("--subject", default="")
    p_msg.add_argument("--exchange", dest="exchange_id", default="")

    p_link = sub.add_parser("link", help="绑定/解绑/查看同一逻辑项目的多个关联目录")
    p_link.add_argument("--workspace", default=".")
    p_link.add_argument("--action", choices=("link", "unlink", "list"), default="list")
    p_link.add_argument("--peer-path", action="append", default=[], help="关联目录路径（可重复）")
    p_link.add_argument("--note", default="")

    p_search = sub.add_parser("search", help="跨全部已接入 AI 软件、置顶共识与账本检索历史决定")
    p_search.add_argument("query", help="检索关键词")
    p_search.add_argument("--workspace", default=".")
    p_search.add_argument("--scope", default="all", help="all 或指定软件名")
    p_search.add_argument("--limit", type=int, default=8)

    sub.add_parser("serve-mcp", help="以标准 MCP stdio 模式运行")

    args = parser.parse_args(argv)
    norm_rt = normalize_runtime(args.runtime)
    if args.cmd == "serve-mcp":
        mcp_argv = ["--runtime", norm_rt]
        if args.state_dir:
            mcp_argv.extend(["--state-dir", args.state_dir])
        return mcp_main(mcp_argv)

    paths = BridgePaths.detect(ledger_dir=args.state_dir)
    svc = BridgeService(host_runtime=norm_rt, paths=paths)
    ws = str(Path(args.workspace).expanduser().resolve())

    if args.cmd == "status":
        _print_json(svc.bridge_status(ws))
    elif args.cmd == "sync":
        _print_json(svc.peer_sync_context(ws, from_runtime=args.from_runtime, extra_read_paths=args.extra, max_turns=args.turns))
    elif args.cmd == "audit":
        _print_json(svc.peer_audit(ws, args.task, focus_files=args.focus, criteria=args.criteria, target_runtime=args.target, model=args.model, timeout_sec=args.timeout))
    elif args.cmd == "optimize":
        _print_json(svc.peer_optimize(ws, args.task, dissatisfaction=args.dissatisfaction, focus_files=args.focus, target_runtime=args.target, model=args.model, timeout_sec=args.timeout))
    elif args.cmd == "reply":
        _print_json(svc.peer_reply(ws, args.exchange_id, args.message, focus_files=args.focus, target_runtime=args.target, model=args.model, timeout_sec=args.timeout))
    elif args.cmd == "panel":
        _print_json(svc.peer_panel(ws, args.task, mode=args.mode, target_runtimes=args.target or None, focus_files=args.focus, criteria=args.criteria, dissatisfaction=args.dissatisfaction, timeout_sec=args.timeout))
    elif args.cmd == "try-worktree":
        _print_json(svc.peer_try_in_worktree(ws, args.task, target_runtime=args.target, model=args.model, timeout_sec=args.timeout))
    elif args.cmd == "pin":
        _print_json(svc.peer_pin_memory(ws, action=args.action, title=args.title, content=args.content, category=args.category, pin_id=args.pin_id))
    elif args.cmd == "send":
        _print_json(svc.peer_send_message(ws, args.body, to_runtime=args.to_runtime, subject=args.subject, related_exchange_id=args.exchange_id))
    elif args.cmd == "link":
        _print_json(svc.peer_link_workspaces(ws, action=args.action, linked_paths=args.peer_path or None, note=args.note))
    elif args.cmd == "search":
        _print_json(svc.peer_search_history(ws, args.query, runtime=args.scope, limit=args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
