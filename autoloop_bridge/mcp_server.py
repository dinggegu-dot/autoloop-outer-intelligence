"""Autoloop v3 通用多软件 MCP stdio 服务器（原生支持 Antigravity、Codex、Claude Code、DeepSeek Harness 及自定义宿主）。

启动方式示例：
  python3 -B -m autoloop_bridge.mcp_server --runtime antigravity
  python3 -B -m autoloop_bridge.mcp_server --runtime codex
  python3 -B -m autoloop_bridge.mcp_server --runtime claude_code
  python3 -B -m autoloop_bridge.mcp_server --runtime deepseek
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__, normalize_runtime
from .config import BridgePaths
from .drivers import DriverInvocationError
from .ledger import VALID_PIN_CATEGORIES
from .service import BridgeService


PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def _tool_spec(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str],
    *,
    read_only: bool = True,
    open_world: bool = False,
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": read_only,
            "openWorldHint": open_world,
        },
    }


def build_tools(registered_runtimes: tuple[str, ...] = ("codex", "antigravity", "claude_code", "deepseek")) -> list[dict[str, Any]]:
    rt_csv = ", ".join(registered_runtimes)
    return [
        _tool_spec(
            "bridge_status",
            f"纯本地只读：探测本机全部已注册 AI 编程软件（{rt_csv}）的安装、认证、沙箱能力与模型列表，并展示关联目录组、置顶共识数、未读收件箱与各软件最新会话时间线。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
            },
            ["workspace"],
            read_only=True,
            open_world=False,
        ),
        _tool_spec(
            "peer_sync_context",
            "纯本地上下文同步（项目文件严格只读；mark_inbox_read=true 默认更新本机 0600 账本收件箱已读状态）：免手动交接词，按当前项目（及已绑定关联目录组）拉取另一端或全网软件（from_runtime='all'）最新活跃会话、项目置顶共识板（优先展示硬约束，最多 25 条）、未读跨端交接信箱，并与磁盘 Git/文件 mtime 做漂移校准。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "from_runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": f"可选，指定拉取来源（{rt_csv} 或 'all' 拉取全网对端），默认智能选择最近活跃对端",
                },
                "extra_read_paths": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "可选，附加核对的关联文件或目录绝对路径",
                },
                "max_turns": {"type": "integer", "minimum": 1, "maximum": 30, "description": "提取最近轮数，默认 8"},
                "mark_inbox_read": {"type": "boolean", "description": "是否将当前端收件箱未读消息标为已读，默认 true"},
            },
            ["workspace"],
            read_only=False,
            open_world=False,
        ),
        _tool_spec(
            "peer_audit",
            f"在当前窗口内一键呼叫任意对端 AI（{rt_csv}）对当前成果做独立 P0/P1/P2 审计（用户项目文件严格只读；自动携带最多 25 条项目置顶共识[constraint 最高优先]、脱敏上下文与 Diff；codex / antigravity / claude_code 支持附图、model 覆盖与工作区外只读路径，deepseek 不支持时显式报错；结果在 0600 账本留痕支持 peer_reply 多轮追问）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "task": {"type": "string", "minLength": 1, "description": "本次希望对方审计的目标与重点"},
                "focus_files": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "可选，重点核查的文件、目录或截图绝对路径（deepseek 与自定义引擎不支持截图附件）",
                },
                "criteria": {"type": "string", "description": "可选，补充验收标准或硬性约束"},
                "target_runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": f"可选，指定目标软件（{rt_csv}；支持别名 agy / claude / dsh），默认智能路由对端",
                },
                "model": {"type": "string", "minLength": 1, "description": "可选，指定对端模型 slug（deepseek 由 profile 决定，不支持单次覆盖）"},
                "timeout_sec": {"type": "integer", "minimum": 15, "maximum": 600, "description": "超时秒数，默认 180"},
            },
            ["workspace", "task"],
            read_only=True,
            open_world=True,
        ),
        _tool_spec(
            "peer_optimize",
            f"当对当前设计、文案或代码不满意时，一键呼叫任意对端 AI（{rt_csv}）在只读沙箱内独立诊断并回传 1–3 套可落地优化方案（codex / antigravity / claude_code 支持附图与 model 覆盖；支持后续 peer_reply 多轮探讨或切端接棒）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "task": {"type": "string", "minLength": 1, "description": "需要优化的对象与期望目标"},
                "dissatisfaction": {"type": "string", "description": "当前具体觉得别扭或不满意的地方"},
                "focus_files": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "可选，相关源码、文档或渲染截图绝对路径（deepseek 与自定义引擎不支持截图附件）",
                },
                "target_runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": f"可选，指定目标软件（{rt_csv}；支持别名 agy / claude / dsh），默认智能路由对端",
                },
                "model": {"type": "string", "minLength": 1, "description": "可选，指定对端模型 slug（deepseek 不支持单次覆盖）"},
                "timeout_sec": {"type": "integer", "minimum": 15, "maximum": 600, "description": "超时秒数，默认 180"},
            },
            ["workspace", "task"],
            read_only=True,
            open_world=True,
        ),
        _tool_spec(
            "peer_reply",
            "基于同项目组上一轮 exchange_id 与对端 AI 进行多轮连续追问、技术辩论或改后复核（严格校验工作区归属；优先原生 resume 对端同一 session_id，反向回问、切换目标或原会话不可恢复时自动回退为携带围栏历史链的新会话，由 native_session_resumed 与 resumed_from_session 标明；用户项目文件严格只读）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "exchange_id": {"type": "string", "minLength": 4, "description": "同项目组上一轮账本 ID（如 ex-xxxx）"},
                "message": {"type": "string", "minLength": 1, "description": "本轮追问、约束说明或请求复核的修改说明"},
                "focus_files": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "可选，本轮新增或修改后需重点复核的文件/截图路径（deepseek 与自定义引擎不支持截图附件）",
                },
                "target_runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": "可选，默认自动路由给该 exchange_id 对应的另一方软件",
                },
                "model": {"type": "string", "minLength": 1, "description": "可选，指定对端模型 slug（deepseek 不支持单次覆盖）"},
                "timeout_sec": {"type": "integer", "minimum": 15, "maximum": 600, "description": "超时秒数，默认 180"},
            },
            ["workspace", "exchange_id", "message"],
            read_only=True,
            open_world=True,
        ),
        _tool_spec(
            "peer_panel",
            f"多软件并发盲审/方案会诊：基于会诊启动前冻结的同一份上下文快照，并发派发只读审计或优化请求（未传 target_runtimes 时自动召集本机全部 available=true 的非宿主对端；显式传参时支持指定 1~6 个非宿主已注册对端，未就绪或单端调用异常将自动隔离记入 failed_runtimes 而不中断其余对端会诊）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "task": {"type": "string", "minLength": 1, "description": "会诊审计或优化任务描述"},
                "mode": {"type": "string", "enum": ["audit", "optimize"], "description": "会诊模式：audit（盲审）或 optimize（方案比选），默认 audit"},
                "target_runtimes": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "可选，显式指定 1~6 个参会对端软件（不含当前宿主自身；单端不可用时记入 failed_runtimes），默认自动召集全部 available=true 对端",
                },
                "focus_files": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "可选，重点文件、目录或截图绝对路径",
                },
                "criteria": {"type": "string", "description": "可选，audit 模式下的补充验收标准"},
                "dissatisfaction": {"type": "string", "description": "可选，optimize 模式下当前不满意的具体点"},
                "timeout_sec": {"type": "integer", "minimum": 15, "maximum": 600, "description": "单引擎超时秒数，默认 180"},
            },
            ["workspace", "task"],
            read_only=True,
            open_world=True,
        ),
        _tool_spec(
            "peer_try_in_worktree",
            f"基于当前 HEAD 创建独立 detach Git 工作树，让指定对端软件（{rt_csv}）在隔离目录中真动手试改一版并返回变更清单、SHA-256 指纹与 Diff（绝不修改主工作区文件）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "Git 仓库工作区绝对路径"},
                "task": {"type": "string", "minLength": 1, "description": "希望对方在隔离工作树中实现或重构的任务"},
                "target_runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": f"可选，指定执行试改的软件（{rt_csv}），默认智能选择对端",
                },
                "model": {"type": "string", "minLength": 1, "description": "可选，指定对端模型 slug（deepseek 不支持单次覆盖）"},
                "timeout_sec": {"type": "integer", "minimum": 30, "maximum": 600, "description": "超时秒数，默认 240"},
            },
            ["workspace", "task"],
            read_only=False,
            open_world=True,
        ),
        _tool_spec(
            "peer_pin_memory",
            "纯本地共享记忆板（写入 0600 账本，不改项目文件、不联网）：置顶、列出或移除同项目组跨所有 AI 软件共享的硬约束（constraint）、关键决策（decision）、里程碑（milestone）与备忘（note）；默认 action='list'、默认 category='decision'，跨端呼叫按硬约束最高优先最多注入 25 条（返回字段全部经证据围栏包裹）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "action": {"type": "string", "enum": ["add", "list", "remove"], "description": "操作类型：add / list / remove，默认 list"},
                "category": {
                    "type": "string",
                    "enum": list(VALID_PIN_CATEGORIES),
                    "description": "条目类别：constraint（硬约束）/ decision（决策）/ milestone（里程碑）/ note（备忘）",
                },
                "title": {"type": "string", "description": "action='add' 时的简短标题"},
                "content": {"type": "string", "description": "action='add' 时的具体约束或决策内容"},
                "pin_id": {"type": "string", "description": "action='remove' 时要移除的 pin-xxxx ID"},
            },
            ["workspace"],
            read_only=False,
            open_world=False,
        ),
        _tool_spec(
            "peer_send_message",
            f"纯本地跨软件交接信箱（写入 0600 账本，不联网）：向指定软件（{rt_csv}）或 '*'（全体软件广播）投递结构化交接便签或待办提醒；目标软件调用 peer_sync_context 时自动置顶收到。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "body": {"type": "string", "minLength": 1, "description": "交接消息正文"},
                "to_runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": f"接收方软件（{rt_csv} 或 '*' 广播给全体对端），默认 '*'",
                },
                "subject": {"type": "string", "description": "可选，消息主题"},
                "related_exchange_id": {"type": "string", "description": "可选，关联的审计/优化账本 ID（ex-xxxx）"},
            },
            ["workspace", "body"],
            read_only=False,
            open_world=False,
        ),
        _tool_spec(
            "peer_link_workspaces",
            "纯本地项目目录组绑定：当同一逻辑项目在不同软件中打开了平行关联目录（例如软件 A 打开「职业规划」、软件 B 打开「艺术」）时，将它们持久绑定为同一项目组，此后会话同步、共识板、信箱与检索自动跨目录贯通。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前主工作区绝对路径"},
                "action": {"type": "string", "enum": ["link", "unlink", "list"], "description": "操作：link / unlink / list，默认 list"},
                "linked_paths": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "action='link' 或 'unlink' 时的关联目录绝对路径列表",
                },
                "note": {"type": "string", "description": "可选，绑定备注"},
            },
            ["workspace"],
            read_only=False,
            open_world=False,
        ),
        _tool_spec(
            "peer_search_history",
            f"纯本地只读：按关键词同时跨全部已接入 AI 软件（{rt_csv}）、置顶共识板与共享账本检索同项目组的历史讨论与决定（结果全部脱敏并加围栏）。",
            {
                "workspace": {"type": "string", "minLength": 1, "description": "当前项目工作区绝对路径"},
                "query": {"type": "string", "minLength": 1, "description": "检索关键词"},
                "runtime": {
                    "type": "string",
                    "minLength": 1,
                    "description": f"检索范围：'all'（默认，检索全部软件，亦兼容 'both'）或指定单一软件（{rt_csv}）",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "最多返回条数，默认 8"},
            },
            ["workspace", "query"],
            read_only=True,
            open_world=False,
        ),
    ]


# 默认静态工具表（供外部静态内省；运行期 McpSession 会按 service.registered_runtimes() 动态刷新描述）
TOOLS: list[dict[str, Any]] = build_tools()
TOOLS_BY_NAME: dict[str, dict[str, Any]] = {spec["name"]: spec for spec in TOOLS}


def _validate_tool_args(spec: dict[str, Any], args: dict[str, Any]) -> None:
    """严格执行 inputSchema 的必填、额外字段、类型、枚举、布尔、字符串长度与整数上下界校验。"""
    schema = spec["inputSchema"]
    props = schema["properties"]
    required = schema.get("required") or []

    for req_key in required:
        if req_key not in args:
            raise ValueError(f"缺少必填参数：{req_key}")

    if schema.get("additionalProperties") is False:
        unknown = [k for k in args if k not in props]
        if unknown:
            raise ValueError(f"包含未声明的额外参数：{', '.join(sorted(unknown))}")

    for key, val in args.items():
        rule = props[key]
        expected = rule.get("type")
        if expected == "string":
            if not isinstance(val, str):
                raise ValueError(f"参数 {key} 必须为字符串")
            if "minLength" in rule and len(val) < rule["minLength"]:
                raise ValueError(f"参数 {key} 不能为空")
            if "enum" in rule and val not in rule["enum"]:
                raise ValueError(f"参数 {key} 必须为 {rule['enum']} 之一")
        elif expected == "boolean":
            if type(val) is not bool:
                raise ValueError(f"参数 {key} 必须为布尔值")
        elif expected == "integer":
            if type(val) is not int:
                raise ValueError(f"参数 {key} 必须为整数")
            if "minimum" in rule and val < rule["minimum"]:
                raise ValueError(f"参数 {key} 不能小于 {rule['minimum']}")
            if "maximum" in rule and val > rule["maximum"]:
                raise ValueError(f"参数 {key} 不能大于 {rule['maximum']}")
        elif expected == "array":
            if not isinstance(val, list):
                raise ValueError(f"参数 {key} 必须为数组")
            item_rule = rule.get("items") or {}
            for idx, elem in enumerate(val):
                if item_rule.get("type") == "string":
                    if not isinstance(elem, str) or ("minLength" in item_rule and len(elem) < item_rule["minLength"]):
                        raise ValueError(f"参数 {key}[{idx}] 必须为非空字符串")


def _rpc_error(identifier: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message}}


class McpSession:
    """无状态外层的标准 MCP JSON-RPC 2.0 会话处理器。"""

    def __init__(self, service: BridgeService):
        self.service = service
        self.version: str | None = None
        self.ready = False
        self._tools = build_tools(self.service.registered_runtimes())
        self._tools_by_name = {spec["name"]: spec for spec in self._tools}

    def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(name, str) or not isinstance(args, dict):
            return {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"error": "invalid_tool_params"}, ensure_ascii=False)}],
            }
        spec = self._tools_by_name.get(name)
        if spec is None:
            return {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"error": f"unknown_tool: {name}"}, ensure_ascii=False)}],
            }
        try:
            _validate_tool_args(spec, args)
            if name == "bridge_status":
                payload = self.service.bridge_status(args["workspace"])
            elif name == "peer_sync_context":
                payload = self.service.peer_sync_context(
                    args["workspace"],
                    from_runtime=args.get("from_runtime"),
                    extra_read_paths=args.get("extra_read_paths"),
                    max_turns=args.get("max_turns", 8),
                    mark_inbox_read=args.get("mark_inbox_read", True),
                )
            elif name == "peer_audit":
                payload = self.service.peer_audit(
                    args["workspace"],
                    args["task"],
                    focus_files=args.get("focus_files"),
                    criteria=args.get("criteria") or "",
                    target_runtime=args.get("target_runtime"),
                    model=args.get("model"),
                    timeout_sec=args.get("timeout_sec", 180),
                )
            elif name == "peer_optimize":
                payload = self.service.peer_optimize(
                    args["workspace"],
                    args["task"],
                    dissatisfaction=args.get("dissatisfaction") or "",
                    focus_files=args.get("focus_files"),
                    target_runtime=args.get("target_runtime"),
                    model=args.get("model"),
                    timeout_sec=args.get("timeout_sec", 180),
                )
            elif name == "peer_reply":
                payload = self.service.peer_reply(
                    args["workspace"],
                    args["exchange_id"],
                    args["message"],
                    focus_files=args.get("focus_files"),
                    target_runtime=args.get("target_runtime"),
                    model=args.get("model"),
                    timeout_sec=args.get("timeout_sec", 180),
                )
            elif name == "peer_panel":
                payload = self.service.peer_panel(
                    args["workspace"],
                    args["task"],
                    mode=args.get("mode") or "audit",
                    target_runtimes=args.get("target_runtimes"),
                    focus_files=args.get("focus_files"),
                    criteria=args.get("criteria") or "",
                    dissatisfaction=args.get("dissatisfaction") or "",
                    timeout_sec=args.get("timeout_sec", 180),
                )
            elif name == "peer_try_in_worktree":
                payload = self.service.peer_try_in_worktree(
                    args["workspace"],
                    args["task"],
                    target_runtime=args.get("target_runtime"),
                    model=args.get("model"),
                    timeout_sec=args.get("timeout_sec", 240),
                )
            elif name == "peer_pin_memory":
                payload = self.service.peer_pin_memory(
                    args["workspace"],
                    action=args.get("action") or "list",
                    title=args.get("title") or "",
                    content=args.get("content") or "",
                    category=args.get("category") or "decision",
                    pin_id=args.get("pin_id") or "",
                )
            elif name == "peer_send_message":
                payload = self.service.peer_send_message(
                    args["workspace"],
                    args["body"],
                    to_runtime=args.get("to_runtime") or "*",
                    subject=args.get("subject") or "",
                    related_exchange_id=args.get("related_exchange_id") or "",
                )
            elif name == "peer_link_workspaces":
                payload = self.service.peer_link_workspaces(
                    args["workspace"],
                    action=args.get("action") or "list",
                    linked_paths=args.get("linked_paths"),
                    note=args.get("note") or "",
                )
            elif name == "peer_search_history":
                payload = self.service.peer_search_history(
                    args["workspace"],
                    args["query"],
                    runtime=args.get("runtime") or "all",
                    limit=args.get("limit", 8),
                )
            else:
                raise ValueError(f"unknown_tool: {name}")
            return {
                "isError": False,
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
            }
        except DriverInvocationError as exc:
            return {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"error": exc.code, "message": str(exc), "detail": exc.detail}, ensure_ascii=False)}],
            }
        except (KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
            return {
                "isError": True,
                "content": [{"type": "text", "text": json.dumps({"error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False)}],
            }

    def dispatch(self, request: Any) -> dict[str, Any] | None:
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return _rpc_error(None, -32600, "Invalid Request")
        identifier = request.get("id")
        method = request.get("method")
        if not isinstance(method, str) or ("id" in request and type(identifier) not in (int, str)):
            return _rpc_error(None, -32600, "Invalid Request")

        if "id" not in request:
            if method == "notifications/initialized" and self.version is not None:
                self.ready = True
            return None

        params = request.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _rpc_error(identifier, -32602, "Invalid params")

        if method == "ping":
            return {"jsonrpc": "2.0", "id": identifier, "result": {}}
        if method == "initialize":
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                return _rpc_error(identifier, -32602, "Missing protocolVersion")
            self.version = version if version in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return {
                "jsonrpc": "2.0",
                "id": identifier,
                "result": {
                    "protocolVersion": self.version,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "autoloop-bridge", "version": __version__},
                },
            }
        if not self.ready:
            return _rpc_error(identifier, -32002, "Server not initialized")
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": identifier, "result": {"tools": self._tools}}
        if method == "tools/call":
            return {"jsonrpc": "2.0", "id": identifier, "result": self._call_tool(params)}
        return _rpc_error(identifier, -32601, f"Method not found: {method}")

    def receive(self, request: Any) -> Any:
        if not isinstance(request, list):
            return self.dispatch(request)
        if not request:
            return _rpc_error(None, -32600, "Invalid Request")
        replies = [r for item in request if (r := self.dispatch(item)) is not None]
        return replies or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autoloop v3 多软件通用直连 MCP Server (stdio)")
    parser.add_argument(
        "--runtime",
        required=True,
        help="当前挂载宿主标识（如 codex / antigravity / claude_code / deepseek 或自定义引擎 ID）",
    )
    parser.add_argument("--state-dir", default=None, help="可选，指定共享账本目录")
    args = parser.parse_args(argv)

    paths = BridgePaths.detect(ledger_dir=args.state_dir)
    service = BridgeService(host_runtime=normalize_runtime(args.runtime), paths=paths)
    session = McpSession(service)

    for raw_line in sys.stdin.buffer:
        if not raw_line.strip():
            continue
        try:
            req = json.loads(raw_line.decode("utf-8"))
        except (UnicodeError, ValueError):
            resp = _rpc_error(None, -32700, "Parse error")
        else:
            resp = session.receive(req)
        if resp is not None:
            sys.stdout.buffer.write(json.dumps(resp, ensure_ascii=False).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
