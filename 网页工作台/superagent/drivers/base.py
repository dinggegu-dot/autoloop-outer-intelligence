"""Autoloop 双 CLI（Codex CLI + Antigravity CLI）统一驱动协议与公共类型。"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Callable

from superagent.goal_app_server import GoalAppServerError


CODEX_RUNTIME = 'codex-app-server'
AGY_RUNTIME = 'antigravity-cli'
DETERMINISTIC_RUNTIME = 'deterministic'

MODE_STRUCTURED_ONLY = 'structured-only'
MODE_WORKSPACE_RO = 'workspace-ro'
MODE_WORKSPACE_RW = 'workspace-rw'
VALID_MODES = (MODE_STRUCTURED_ONLY, MODE_WORKSPACE_RO, MODE_WORKSPACE_RW)

SAFE_MODEL_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{1,63}$')
VALID_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max', 'auto')


class DriverError(GoalAppServerError):
    """CodexDriver 与 AgyDriver 共享的标准故障异常（沿用 GoalAppServerError 语义）。"""

    def __init__(self, code: str, message: str, *, categories: tuple[str, ...] = (), evidence: dict[str, Any] | None = None):
        super().__init__(code, message, categories=categories, evidence=evidence)


@dataclass
class DriverRequest:
    """跨引擎统一的单次角色调用请求。"""

    role: str
    mode: str
    model: str
    effort: str
    prompt: str
    schema: dict[str, Any]
    workspace: Path | str | None
    output_dir: Path | str
    deadline: float
    launch_gate: Callable[[], Any] = contextlib.nullcontext
    read_challenge: dict[str, dict[str, str]] | None = None
    extra_denied_paths: tuple[Path, ...] = ()
    sandbox_verify: bool = False
    system_instruction: str = ''
    evidence_bundle: dict[str, Any] | None = None

    def validate(self) -> None:
        if self.mode not in VALID_MODES:
            raise DriverError('invalid_assignment', f'不支持的执行模式：{self.mode}')
        if not isinstance(self.model, str) or not SAFE_MODEL_SLUG_RE.fullmatch(self.model):
            raise DriverError('invalid_assignment', '模型标识格式无效')
        if not isinstance(self.effort, str) or self.effort not in VALID_EFFORTS:
            raise DriverError('invalid_assignment', '推理强度无效')
        if not isinstance(self.prompt, str) or not self.prompt.strip():
            raise DriverError('invalid_assignment', '角色提示词不能为空')
        if type(self.schema) is not dict or self.schema.get('type') != 'object':
            raise DriverError('invalid_assignment', '角色输出 Schema 必须是 JSON object')
        if self.mode in (MODE_WORKSPACE_RO, MODE_WORKSPACE_RW) and not self.workspace:
            raise DriverError('invalid_assignment', f'{self.mode} 模式必须提供有效工作区路径')


@dataclass
class DriverProbe:
    """单个本机软件引擎的探测快照（只含状态与脱敏目录，不含密钥或私密路径）。"""

    runtime: str
    label: str
    provider: str
    installed: bool
    available: bool
    signed_verified: bool | None = None
    sandbox_strategy: str = ''
    models: dict[str, str] = field(default_factory=dict)
    model_efforts: dict[str, tuple[str, ...]] = field(default_factory=dict)
    unavailable_models: dict[str, str] = field(default_factory=dict)
    capabilities: dict[str, Any] = field(default_factory=dict)
    status_hint: str = ''

    def to_dict(self) -> dict[str, Any]:
        return {
            'runtime': self.runtime,
            'label': self.label,
            'provider': self.provider,
            'installed': self.installed,
            'available': self.available,
            'signed_verified': self.signed_verified,
            'sandbox_strategy': self.sandbox_strategy,
            'models': dict(self.models),
            'model_efforts': {k: list(v) for k, v in self.model_efforts.items()},
            'unavailable_models': dict(self.unavailable_models),
            'capabilities': dict(self.capabilities),
            'status_hint': self.status_hint,
        }


class RuntimeDriver:
    """所有本机软件驱动的抽象基类（零独立 API Key）。"""

    runtime: str = ''
    label: str = ''
    provider: str = ''

    def probe(self) -> DriverProbe:
        raise NotImplementedError

    def discover_models(self) -> dict[str, dict[str, str]]:
        raise NotImplementedError

    def invoke(self, request: DriverRequest) -> dict[str, Any]:
        raise NotImplementedError
