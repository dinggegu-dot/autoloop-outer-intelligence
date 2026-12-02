"""基于 Google Antigravity (AGY) SDK 的 Autoloop SuperAgent 编排层。

核心设计：
- 外层保留 Autoloop SQLite 账本、版本绑定、授权与 SHA-256 归档作为唯一事实来源；
- 使用 AGY SDK 原生能力驱动四个职责正交的精锐 Agent：
  1. Super-Router（自治路由 + 五步确认漏斗）
  2. Capability Worker（独占写入域横向并行执行，一次落盘）
  3. Shadow Verifier（与执行者同步并跑的影子取证验收）
  4. Steward（旁路异步自愈、PR 审计分流与退回规则沉淀）
- 双运行时兼容：在安装了 google-antigravity 的 Python 3.11/3.12 环境中直接调用真实 SDK；
  在系统 Python 3.9 无依赖环境下仍可运行完整契约校验、确定性路由/分流与离线测试。
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
from typing import Any

from .schemas import (
    BatchedDecisionBoard,
    ConfirmedDecisionRecord,
    ContrastOption,
    DecisionQuestion,
    ReconFact,
    ShadowVerifyReport,
    SpecContrastSlice,
    StewardInsight,
    SuperAgentPlan,
    TriageItem,
    WorkPackageDAG,
    WorkPackageNode,
)

__all__ = [
    'BatchedDecisionBoard',
    'ConfirmedDecisionRecord',
    'ContrastOption',
    'DecisionQuestion',
    'ReconFact',
    'ShadowVerifyReport',
    'SpecContrastSlice',
    'StewardInsight',
    'SuperAgentPlan',
    'TriageItem',
    'WorkPackageDAG',
    'WorkPackageNode',
    'AGENT_CATALOG',
    'has_agy_sdk',
    'sdk_runtime_status',
]

AGENT_CATALOG: list[dict[str, Any]] = [
    {
        'id': 'super_router',
        'name': '自治评估与拆包 Agent',
        'english_name': 'Super-Router & Confirmation Architect',
        'layer': 'outer',
        'execution_mode': 'single_shot_preflight',
        'behavior': 'interactive',
        'summary': '静默只读预取本地背景、按可逆性分三桶压缩确认问题、必要时并发触发 20 秒决策断面对比，并按写入域无冲突横向拆包。',
        'latency_budget_seconds': 20,
        'sdk_features': ['LocalAgentConfig', 'response_schema', 'AgentBehavior.INTERACTIVE', 'hooks.on_interaction'],
    },
    {
        'id': 'capability_worker',
        'name': '独占域执行 Agent',
        'english_name': 'Horizontal Capability Worker (1..N)',
        'layer': 'inner_parallel',
        'execution_mode': 'horizontal_parallel',
        'behavior': 'autonomous',
        'summary': '按无冲突写入目录横向并发执行，独占 worktree 一次性落盘并完成 OS 级沙箱自测，彻底废除初稿加重写双重耗时。',
        'latency_budget_seconds': 300,
        'sdk_features': ['SubagentConfig', 'policy.workspace_only', 'RunCommandConfig(enable_sandbox=True)', 'BudgetConfig'],
    },
    {
        'id': 'shadow_verifier',
        'name': '影子取证验收 Agent',
        'english_name': 'Shadow Evidence Verifier',
        'layer': 'inner_parallel',
        'execution_mode': 'shadow_concurrent',
        'behavior': 'autonomous',
        'summary': '与执行者同一秒并行启动，提前备好边界测试与视觉/Diff 核对项；成品落盘后 0 等待开验，拦下低级缺陷并触发靶向快修。',
        'latency_budget_seconds': 90,
        'sdk_features': ['SubagentConfig', 'policy.deny_all + read-only allowlist', 'hooks.stop', 'response_schema'],
    },
    {
        'id': 'steward',
        'name': '异步自愈与复盘管家 Agent',
        'english_name': 'Out-of-Band Steward',
        'layer': 'out_of_band',
        'execution_mode': 'async_background',
        'behavior': 'autonomous',
        'summary': '完全跑在主交付链路之外（0 秒阻塞）：巡检卡死与限流、分流 PR 推送后的 Codex 审计意见、并将高频退回批注沉淀为候选默认规则。',
        'latency_budget_seconds': 120,
        'sdk_features': ['hooks.on_tool_error', 'hooks.post_tool_call', 'BudgetConfig', 'response_schema'],
    },
]


def has_agy_sdk() -> bool:
    """检测当前 Python 进程是否安装了 google-antigravity SDK。"""
    try:
        return importlib.util.find_spec('google.antigravity') is not None
    except ModuleNotFoundError:
        return False


def _detect_auth_modes() -> dict[str, bool]:
    adc_path = Path.home() / '.config' / 'gcloud' / 'application_default_credentials.json'
    litert_dir = Path.home() / '.litert-lm' / 'models'
    return {
        'gemini_api_key': bool(os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')),
        'vertex_adc': adc_path.is_file(),
        'vertex_express': bool(os.environ.get('VERTEX_EXPRESS_API_KEY')),
        'local_openai': bool(os.environ.get('AUTOLOOP_LOCAL_OPENAI_BASE_URL')),
        'litert_models': litert_dir.is_dir() and any(litert_dir.iterdir()),
    }


def _detect_venv_python() -> str | None:
    override = os.environ.get('AUTOLOOP_AGY_PYTHON')
    if override and Path(override).is_file():
        return override
    root = Path(__file__).resolve().parents[2]
    candidate = root / '.venv' / 'bin' / 'python'
    return str(candidate) if candidate.is_file() else None


def sdk_runtime_status() -> dict[str, Any]:
    """返回 AGY SDK 运行时与鉴权就绪状态（绝不返回任何密钥明文）。"""
    auth = _detect_auth_modes()
    installed = has_agy_sdk()
    venv_python = _detect_venv_python()
    sdk_version = None
    if installed:
        try:
            from importlib.metadata import version
            sdk_version = version('google-antigravity')
        except Exception:
            sdk_version = 'installed'
    active_backend = next((name for name, ready in auth.items() if ready), None)
    return {
        'sdk_installed': installed,
        'sdk_version': sdk_version,
        'python_version': f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}',
        'venv_python_detected': bool(venv_python),
        'auth_ready': any(auth.values()),
        'active_backend': active_backend,
        'supported_backends': auth,
        'setup_hint': (
            'AGY SDK 与鉴权已就绪，可直接运行实时多 Agent 编排。'
            if (installed and any(auth.values()))
            else '请在独立 Python 3.11/3.12 虚拟环境安装 requirements-agy.txt，并配置 GEMINI_API_KEY、Vertex AI 或本地模型后启用实时调用；离线编排与策略校验已可用。'
        ),
        'agents': AGENT_CATALOG,
    }
