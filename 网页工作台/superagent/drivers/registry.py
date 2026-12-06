"""双 CLI 驱动注册表、实时健康快照与动态厂商授权判定。"""
from __future__ import annotations

import sys
from typing import Any

from .agy_driver import AgyDriver
from .base import AGY_RUNTIME, CODEX_RUNTIME, DETERMINISTIC_RUNTIME, RuntimeDriver
from .codex_driver import CodexDriver


_DRIVERS: dict[str, RuntimeDriver] = {
    CODEX_RUNTIME: CodexDriver(),
    AGY_RUNTIME: AgyDriver(),
}


def get_driver(runtime: str) -> RuntimeDriver:
    driver = _DRIVERS.get(runtime)
    if driver is None:
        raise ValueError(f'未知执行驱动：{runtime}')
    return driver


def probe_all_drivers() -> dict[str, dict[str, Any]]:
    return {name: driver.probe().to_dict() for name, driver in _DRIVERS.items()}


def required_providers(profile: dict[str, Any] | None) -> tuple[str, ...]:
    """根据工单冻结配置精确返回实际涉及的外部软件厂商（'codex' / 'antigravity'）。"""
    if not isinstance(profile, dict):
        return ('codex',)
    runtimes: set[str] = set()
    version = profile.get('version')
    role_runtimes = profile.get('role_runtimes') or {}
    if isinstance(role_runtimes, dict):
        runtimes.update(str(v) for v in role_runtimes.values() if v)
    selections = profile.get('selections') or {}
    if isinstance(selections, dict):
        for choice in selections.values():
            if isinstance(choice, dict) and choice.get('runtime'):
                runtimes.add(str(choice['runtime']))
    if not isinstance(version, int) or version < 7:
        # 历史 v1–v6 外层默认固定走 Codex
        runtimes.add(CODEX_RUNTIME)
    else:
        # v7 任何未显式覆写的角色继承 profile['runtime']（默认 codex-app-server）
        default_rt = str(profile.get('runtime') or CODEX_RUNTIME)
        roles = profile.get('roles') or {}
        for role in roles:
            if role not in role_runtimes:
                runtimes.add(default_rt)
    providers: list[str] = []
    if CODEX_RUNTIME in runtimes:
        providers.append('codex')
    if AGY_RUNTIME in runtimes:
        providers.append('antigravity')
    return tuple(providers)


def runtime_status_snapshot(agent_catalog: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """统一工作台「Agent 中枢」与 `/api/outer/runtime-status`、`/api/outer/agy-status` 的权威事实快照。"""
    probes = probe_all_drivers()
    codex = probes[CODEX_RUNTIME]
    agy = probes[AGY_RUNTIME]
    active_backends = [
        name for name, ok in (('codex_cli', codex['available']), ('agy_cli', agy['available'])) if ok
    ]
    if active_backends:
        hint = '双 CLI 平权就绪：可按角色自由切换 Codex 与 Google Antigravity（免独立 API Key）。'
        if len(active_backends) == 1:
            ready_label = 'Codex CLI' if active_backends[0] == 'codex_cli' else 'Google Antigravity CLI'
            hint = f'当前 {ready_label} 在线可用（免独立 API Key）。'
    else:
        hint = '未检测到可用的 Codex 或 Antigravity CLI，当前仅支持本机确定性处理。'
    return {
        'python_version': f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}',
        'zero_api_key_mode': True,
        'drivers': probes,
        'codex_cli_detected': codex['installed'],
        'codex_cli_available': codex['available'],
        'agy_cli_detected': agy['installed'],
        'agy_cli_available': agy['available'],
        'agy_cli_signed': agy['signed_verified'],
        'sdk_installed': False,
        'sdk_version': None,
        'venv_python_detected': False,
        'auth_ready': bool(active_backends),
        'auth_config_detected': bool(active_backends),
        'active_backend': active_backends[0] if active_backends else None,
        'active_backends': active_backends,
        'recommended_backend': 'agy_cli' if agy['available'] else ('codex_cli' if codex['available'] else DETERMINISTIC_RUNTIME),
        'live_orchestration_enabled': bool(active_backends),
        'supported_backends': {
            'codex_cli': codex['available'],
            'agy_cli': agy['available'],
            'gemini_api_key': False,
            'vertex_adc': False,
            'vertex_express': False,
            'local_openai': False,
        },
        'setup_hint': hint,
        'agents': list(agent_catalog or []),
    }
