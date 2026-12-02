"""Autoloop SuperAgent 的编排契约与 AGY SDK 配置。"""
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
        'summary': '只读整理本机授权背景、压缩确认问题、按互斥写入域规划工作包。',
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
        'summary': '由宿主分派并行工作包。SDK 仅能读取指定路径内的文本，交付写入及验收由宿主调度。',
        'latency_budget_seconds': 300,
        'sdk_features': ['LocalAgentConfig', 'policy.workspace_only', 'BudgetConfig'],
    },
    {
        'id': 'shadow_verifier',
        'name': '影子取证验收 Agent',
        'english_name': 'Shadow Evidence Verifier',
        'layer': 'inner_parallel',
        'execution_mode': 'shadow_concurrent',
        'behavior': 'autonomous',
        'summary': '由宿主预热并验收已交付的成品，SDK 配置只读，可输出结构化取证报告。',
        'latency_budget_seconds': 90,
        'sdk_features': ['LocalAgentConfig', 'policy.deny_all', 'hooks.stop', 'response_schema'],
    },
    {
        'id': 'steward',
        'name': '异步自愈与复盘管家 Agent',
        'english_name': 'Out-of-Band Steward',
        'layer': 'out_of_band',
        'execution_mode': 'async_background',
        'behavior': 'autonomous',
        'summary': '整理 PR 审计意见，基于退回批注和历史小队表现提出规则及路由建议。',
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
    return {
        'gemini_api_key': bool(os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')),
        'vertex_adc': bool(os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')),
        'vertex_express': bool(os.environ.get('VERTEX_EXPRESS_API_KEY')),
        'local_openai': bool(os.environ.get('AUTOLOOP_LOCAL_OPENAI_BASE_URL')),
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
    return {
        'sdk_installed': installed,
        'sdk_version': sdk_version,
        'python_version': f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}',
        'venv_python_detected': bool(venv_python),
        'auth_ready': False,
        'auth_config_detected': any(auth.values()),
        'active_backend': None,
        'live_orchestration_enabled': False,
        'supported_backends': auth,
        'setup_hint': (
            '已检测到 SDK。当前使用本机编排，实时多 Agent 尚未接通。'
            if installed
            else '当前使用本机编排。可在独立 Python 3.11/3.12 环境安装 requirements-agy.txt 验证 SDK 配置。'
        ),
        'agents': AGENT_CATALOG,
    }
