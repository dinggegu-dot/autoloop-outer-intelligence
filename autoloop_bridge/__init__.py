"""Autoloop v3 — 多软件通用原生直连协同总线（Universal Coding-Agent Interop Bus）。

在保留零套壳 UI、零额外中转云、100% 复用本机已登录订阅的前提下，将双软件协同桥升级为 N×N 通用本地 AI 编程软件直连网络：
1. 原生内置四大一等公民适配器：OpenAI Codex、Google Antigravity（AGY）、Anthropic Claude Code、DeepSeek Harness（DSH），并支持通过 harnesses.json 零代码扩展任意新 CLI；
2. 完整双向与多向沟通闭环：在只读独立审计（peer_audit）与优化方案（peer_optimize）之上，补齐原生会话多轮追问续聊（peer_reply）、多引擎并发盲审会诊（peer_panel）、项目置顶共识板（peer_pin_memory）、定向交接信箱（peer_send_message）与跨关联目录项目组绑定（peer_link_workspaces）；
3. 磁盘客观真相校准与零污染隔离 Git Worktree 试改，所有跨软件上下文均经确定性凭据脱敏与 <peer_context_evidence> 只读围栏隔离。
"""
from __future__ import annotations

__version__ = "3.0.0"

BUILTIN_RUNTIMES = ("codex", "antigravity", "claude_code", "deepseek")
# 向后兼容旧导出名
RUNTIMES = BUILTIN_RUNTIMES

RUNTIME_LABELS: dict[str, str] = {
    "codex": "OpenAI Codex",
    "antigravity": "Google Antigravity",
    "claude_code": "Anthropic Claude Code",
    "deepseek": "DeepSeek Harness",
}

RUNTIME_ALIASES: dict[str, str] = {
    "codex": "codex",
    "openai_codex": "codex",
    "openai-codex": "codex",
    "antigravity": "antigravity",
    "agy": "antigravity",
    "claude_code": "claude_code",
    "claude-code": "claude_code",
    "claude": "claude_code",
    "claudecode": "claude_code",
    "deepseek": "deepseek",
    "dsh": "deepseek",
    "deepseek_harness": "deepseek",
    "deepseek-harness": "deepseek",
}


def normalize_runtime(runtime: str) -> str:
    """将常见别名归一化为标准 runtime 标识；自定义引擎原样保留小写标识。"""
    key = str(runtime or "").strip().lower()
    if not key:
        raise ValueError("runtime 不能为空")
    return RUNTIME_ALIASES.get(key, key)


def runtime_label(runtime: str, custom_labels: dict[str, str] | None = None) -> str:
    norm = normalize_runtime(runtime)
    if custom_labels and norm in custom_labels:
        return custom_labels[norm]
    return RUNTIME_LABELS.get(norm, norm)


def peer_runtime(runtime: str) -> str:
    """向后兼容默认对端推导（多引擎场景优先由 BridgeService 按实时可用性与活跃度动态路由）。"""
    norm = normalize_runtime(runtime)
    if norm == "codex":
        return "antigravity"
    if norm == "antigravity":
        return "codex"
    if norm in BUILTIN_RUNTIMES:
        return "codex"
    raise ValueError(f"Unsupported runtime: {runtime!r}")
