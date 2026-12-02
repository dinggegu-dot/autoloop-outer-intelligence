"""Autoloop SuperAgent 的编排契约与 AGY SDK 配置。"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
from typing import Any

from .cli_backend import (
    AgyCliBackend,
    AgyCliError,
    AgyCliReceipt,
    choose_model_for_role,
    find_agy_executable,
    list_cli_models,
)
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
    'AgyCliBackend',
    'AgyCliError',
    'AgyCliReceipt',
    'choose_model_for_role',
    'find_agy_executable',
    'has_agy_sdk',
    'list_cli_models',
    'resolve_antigravity_backend',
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
        'agy_cli': find_agy_executable() is not None,
        'gemini_api_key': bool(os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')),
        'vertex_adc': bool(os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')),
        'vertex_express': bool(os.environ.get('VERTEX_EXPRESS_API_KEY')),
        'local_openai': bool(os.environ.get('AUTOLOOP_LOCAL_OPENAI_BASE_URL')),
    }


def resolve_antigravity_backend(preferred: str = 'auto') -> str:
    """选择当前优先的 Antigravity 执行后端：agy_cli（免 API Key）> agy_sdk > deterministic。"""
    if preferred in ('agy_cli', 'agy_sdk', 'deterministic'):
        return preferred
    auth = _detect_auth_modes()
    if auth.get('agy_cli'):
        return 'agy_cli'
    if has_agy_sdk() and any(auth.get(k) for k in ('gemini_api_key', 'vertex_adc', 'vertex_express', 'local_openai')):
        return 'agy_sdk'
    return 'deterministic'


def _detect_venv_python() -> str | None:
    override = os.environ.get('AUTOLOOP_AGY_PYTHON')
    if override and Path(override).is_file():
        return override
    root = Path(__file__).resolve().parents[2]
    candidate = root / '.venv' / 'bin' / 'python'
    return str(candidate) if candidate.is_file() else None


def sdk_runtime_status() -> dict[str, Any]:
    """返回 Antigravity (CLI + Python SDK) 运行时状态（绝不返回任何密钥明文或私密路径）。"""
    auth = _detect_auth_modes()
    installed = has_agy_sdk()
    cli_available = bool(auth.get('agy_cli'))
    venv_python = _detect_venv_python()
    sdk_version = None
    if installed:
        try:
            from importlib.metadata import version
            sdk_version = version('google-antigravity')
        except Exception:
            sdk_version = 'installed'
    recommended = 'agy_cli' if cli_available else (
        'agy_sdk' if (installed and any(auth.get(k) for k in ('gemini_api_key', 'vertex_adc', 'vertex_express', 'local_openai')))
        else 'deterministic'
    )
    if cli_available:
        setup_hint = '已检测到本机 Google Antigravity CLI（免 API Key 适配器可用）。当前工作台在本机整理决策板，在线调用需显式授权。'
    elif installed:
        setup_hint = '已检测到 SDK。当前使用本机编排，在线多 Agent 适配器需显式授权后运行。'
    else:
        setup_hint = '当前使用本机编排。可在本机登录 agy CLI（免 Key）或在独立 Python 3.11/3.12 环境安装 requirements-agy.txt。'
    return {
        'agy_cli_available': cli_available,
        'sdk_installed': installed,
        'sdk_version': sdk_version,
        'python_version': f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}',
        'venv_python_detected': bool(venv_python),
        'auth_ready': False,
        'auth_config_detected': any(auth.values()),
        'active_backend': None,
        'recommended_backend': recommended,
        'live_orchestration_enabled': False,
        'supported_backends': auth,
        'setup_hint': setup_hint,
        'agents': AGENT_CATALOG,
    }
