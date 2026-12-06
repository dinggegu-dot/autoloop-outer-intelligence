"""统一 Codex CLI / App Server 驱动（零独立 API Key，复用本机已登录 ChatGPT/Codex 软件）。"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any

from superagent import goal_app_server
from superagent.goal_codex import trusted_cli_environment
from superagent.outer_model import CodexOuterModel, ModelFailure
from superagent.team_profiles import CODEX_EFFORTS, V5_AGENTS

from .base import (
    CODEX_RUNTIME,
    MODE_STRUCTURED_ONLY,
    MODE_WORKSPACE_RO,
    MODE_WORKSPACE_RW,
    DriverError,
    DriverProbe,
    DriverRequest,
    RuntimeDriver,
)


class CodexDriver(RuntimeDriver):
    """封装本机 Codex CLI / App Server，与 AgyDriver 实现完全对等的三种模式。"""

    runtime = CODEX_RUNTIME
    label = 'Codex'
    provider = 'openai'

    def executable(self) -> Path | None:
        try:
            env = trusted_cli_environment()
        except ValueError:
            return None
        found = shutil.which('codex', path=env.get('PATH', os.defpath))
        return Path(found).resolve() if found else None

    def discover_models(self) -> dict[str, dict[str, str]]:
        # Codex CLI 当前通过本机登录配置目录暴露可用模型，保留已知目录并支持后续扩展。
        base_models = V5_AGENTS[CODEX_RUNTIME]['models']
        return {slug: {effort: slug for effort in CODEX_EFFORTS} for slug in base_models}

    def probe(self) -> DriverProbe:
        exe = self.executable()
        base_models = dict(V5_AGENTS[CODEX_RUNTIME]['models'])
        if exe is None:
            return DriverProbe(
                runtime=self.runtime,
                label=self.label,
                provider=self.provider,
                installed=False,
                available=False,
                signed_verified=None,
                sandbox_strategy='codex_app_server',
                models={},
                model_efforts={},
                unavailable_models=base_models,
                capabilities={
                    'structured_only': True,
                    'workspace_ro': True,
                    'workspace_rw': True,
                    'large_repo_native': True,
                    'zero_api_key': True,
                },
                status_hint='未检测到本机 Codex CLI（请确认已安装并登录 Codex）。',
            )
        return DriverProbe(
            runtime=self.runtime,
            label=self.label,
            provider=self.provider,
            installed=True,
            available=True,
            signed_verified=None,
            sandbox_strategy='codex_app_server',
            models=base_models,
            model_efforts={slug: tuple(CODEX_EFFORTS) for slug in base_models},
            unavailable_models={},
            capabilities={
                'structured_only': True,
                'workspace_ro': True,
                'workspace_rw': True,
                'large_repo_native': True,
                'zero_api_key': True,
            },
            status_hint=f'已连接本机 Codex CLI（免 API Key · 可用 {len(base_models)} 个模型 · 原生沙箱）',
        )

    def invoke(self, request: DriverRequest) -> dict[str, Any]:
        request.validate()
        if request.mode in (MODE_WORKSPACE_RO, MODE_WORKSPACE_RW):
            sandbox = 'workspace-write' if request.mode == MODE_WORKSPACE_RW else 'read-only'
            prompt = f'{request.system_instruction}\n\n{request.prompt}' if request.system_instruction else request.prompt
            result = goal_app_server.invoke(
                model=request.model,
                effort=request.effort if request.effort != 'auto' else 'medium',
                sandbox=sandbox,
                prompt=prompt,
                schema=request.schema,
                workspace=request.workspace,
                output_dir=request.output_dir,
                deadline=request.deadline,
                launch_gate=request.launch_gate,
                read_challenge=request.read_challenge,
            )
            return dict(result, driver=self.runtime, mode=request.mode, sandbox_strategy='codex_app_server')

        # MODE_STRUCTURED_ONLY：复用 CodexOuterModel 的只读临时 exec 通道
        remaining_float = request.deadline - time.monotonic()
        if remaining_float <= 0:
            raise DriverError('timeout', 'Codex 角色调用已超过时限')
        remaining = min(120, max(1, int(remaining_float)))
        started_ns = time.time_ns()
        effort = request.effort if request.effort != 'auto' else 'medium'
        outer = CodexOuterModel(model=request.model, timeout=remaining)
        if request.output_dir is not None:
            outer = outer.with_execution(Path(request.output_dir), request.launch_gate)
        full_prompt = f'{request.system_instruction}\n\n{request.prompt}' if request.system_instruction else request.prompt
        audit: dict[str, Any] = {'role': request.role, 'model': request.model, 'effort': effort}
        try:
            reply, usage = outer._execute(
                full_prompt,
                request.schema,
                effort,
                lambda _msg: None,
                evidence=request.evidence_bundle,
                audit=audit,
            )
        except ModelFailure as exc:
            raise DriverError(
                exc.code,
                f'Codex 结构化调用失败：{exc.code}',
                evidence={
                    'driver': self.runtime,
                    'requested_model': request.model,
                    'effort': effort,
                    'mode': request.mode,
                    'started_ns': started_ns,
                    'ended_ns': time.time_ns(),
                    'usage': exc.usage,
                    'tools': audit.get('tools', []),
                    'session': audit.get('session_id'),
                    'failure_code': exc.code,
                },
            ) from None
        return {
            'driver': self.runtime,
            'requested_model': request.model,
            'model': request.model,
            'effort': effort,
            'mode': request.mode,
            'sandbox': 'read-only',
            'sandbox_strategy': 'codex_exec_readonly',
            'session': audit.get('session_id'),
            'usage': usage,
            'usage_source': 'codex' if usage else None,
            'tools': audit.get('tools', []),
            'started_ns': started_ns,
            'ended_ns': time.time_ns(),
            'result': reply,
        }
