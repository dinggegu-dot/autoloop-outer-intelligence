"""免 API Key 的 Google Antigravity (`agy` CLI) 异步并发执行适配器。

核心能力与边界：
1. 直接复用本机 macOS 钥匙串中的 Antigravity Google 账号登录态，无需任何 GEMINI_API_KEY；
2. 复用 goal_antigravity 的 Seatbelt OS 隔离策略与 strict 权限配置，隔绝私人目录与凭据；
3. 每次调用均强制要求调用方显式传入 allow_model_input=True（默认关闭，未授权绝不外发）；
4. 使用 asyncio.create_subprocess_exec 实现真并发：
   - 并发决策断面对比（Builder ‖ Challenger 同时拉起两个隔离 agy 子进程）；
   - 横向并行 Capability Workers ‖ 影子取证 Verifier 同步并跑；
   - 通过 stream-json 将阶段完成事件推给 SuperAgentHooksBridge。
"""
from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any

from .hooks_bridge import SuperAgentHooksBridge
from .schemas import ContrastOption, ShadowVerifyReport, WorkPackageDAG, WorkPackageNode

_SANDBOX_EXEC = Path('/usr/bin/sandbox-exec')
_MAX_PACKET_BYTES = 180_000
_ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')

_CLI_STRICT_SETTINGS = {
    'agentMode': '',
    'toolPermission': 'strict',
    'allowNonWorkspaceAccess': False,
    'disableSlashCommands': True,
    'useG1Credits': False,
    'trustedWorkspaces': [],
    'permissions': {
        'allow': [],
        'ask': [],
        'deny': [
            f'{tool}(*)' for tool in (
                'command', 'unsandboxed', 'read_file', 'write_file', 'read_url', 'execute_url', 'mcp',
            )
        ],
    },
}

# 按角色快慢分层的 Antigravity 模型优先序（经真机实测校准；重任务可通过 model_overrides 切 high）
ROLE_MODEL_PREFERENCES: dict[str, tuple[str, ...]] = {
    'super_router': ('gemini-4-neon-medium', 'gemini-4-neon-high', 'gemini-4-carbon-medium', 'gemini-4-carbon-high'),
    'spec_contrast_builder': ('gemini-4-neon-low', 'gemini-4-carbon-medium', 'gemini-4-carbon-low', 'gemini-4-neon-medium'),
    'spec_contrast_challenger': ('gemini-4-neon-medium', 'gemini-4-neon-high', 'gemini-4-carbon-medium', 'gemini-4-hydrogen-high'),
    'capability_worker': ('gemini-4-carbon-medium', 'gemini-4-neon-medium', 'gemini-4-carbon-high', 'gemini-4-neon-high'),
    'shadow_verifier': ('gemini-4-neon-low', 'gemini-4-neon-medium', 'gemini-4-carbon-medium', 'gemini-4-carbon-low'),
    'steward': ('gemini-4-neon-low', 'gemini-4-carbon-low', 'gemini-4-carbon-medium', 'gemini-4-hydrogen-low'),
}

CONTRAST_OPTION_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'option_id': {'type': 'string'},
        'label': {'type': 'string'},
        'core_claim': {'type': 'string'},
        'tradeoff': {'type': 'string'},
        'biggest_risk': {'type': 'string'},
        'mini_spec': {'type': 'string'},
    },
    'required': ['option_id', 'label', 'core_claim', 'tradeoff', 'biggest_risk', 'mini_spec'],
}

WORKER_OUTPUT_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'summary': {'type': 'string'},
        'artifacts_planned': {'type': 'array', 'items': {'type': 'string'}},
        'self_checks': {'type': 'array', 'items': {'type': 'string'}},
        'assumptions': {'type': 'array', 'items': {'type': 'string'}},
        'l2_blocker': {'type': 'string'},
    },
    'required': ['summary', 'artifacts_planned', 'self_checks', 'assumptions', 'l2_blocker'],
}

SHADOW_PREWARM_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'checks': {'type': 'array', 'items': {'type': 'string'}},
        'risk_focus': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['checks', 'risk_focus'],
}

SHADOW_VERIFY_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'passed': {'type': 'boolean'},
        'evidence_summary': {'type': 'string'},
        'blocking_defects': {
            'type': 'array',
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'properties': {
                    'package_id': {'type': 'string'},
                    'issue': {'type': 'string'},
                },
                'required': ['package_id', 'issue'],
            },
        },
        'assumption_warnings': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['passed', 'evidence_summary', 'blocking_defects', 'assumption_warnings'],
}

SUPER_ROUTER_TRIAGE_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'mandate_tier': {'type': 'string', 'enum': ['L0', 'L1', 'L2']},
        'summary_line': {'type': 'string'},
        'skeleton_preview': {'type': 'array', 'items': {'type': 'string'}},
        'parallel_packages': {
            'type': 'array',
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'properties': {
                    'package_id': {'type': 'string'},
                    'title': {'type': 'string'},
                    'capability': {'type': 'string', 'enum': ['backend', 'frontend', 'docs', 'general']},
                    'write_paths': {'type': 'array', 'items': {'type': 'string'}},
                    'acceptance_focus': {'type': 'array', 'items': {'type': 'string'}},
                },
                'required': ['package_id', 'title', 'capability', 'write_paths', 'acceptance_focus'],
            },
        },
        'load_bearing_topics': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['mandate_tier', 'summary_line', 'skeleton_preview', 'parallel_packages', 'load_bearing_topics'],
}

STEWARD_TRIAGE_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'auto_fix_defects': {'type': 'array', 'items': {'type': 'string'}},
        'human_tradeoffs': {'type': 'array', 'items': {'type': 'string'}},
        'candidate_rules': {'type': 'array', 'items': {'type': 'string'}},
        'routing_recommendation': {'type': 'string'},
    },
    'required': ['auto_fix_defects', 'human_tradeoffs', 'candidate_rules', 'routing_recommendation'],
}

_MODEL_LIST_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}


class AgyCliError(RuntimeError):
    """agy CLI 调用异常，带结构化错误码便于上层退避或降级。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class AgyCliReceipt:
    role: str
    model: str
    conversation_id: str
    structured_output: dict[str, Any]
    usage: dict[str, int] = field(default_factory=dict)
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            'role': self.role,
            'model': self.model,
            'conversation_id': self.conversation_id,
            'structured_output': self.structured_output,
            'usage': self.usage,
            'elapsed_ms': self.elapsed_ms,
        }


def _owner_home() -> Path:
    try:
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except Exception:
        return Path.home()


def _valid_executable(candidate: Path) -> Path | None:
    try:
        if not candidate.is_absolute() or not candidate.is_file() or not os.access(candidate, os.X_OK):
            return None
        info = candidate.stat()
    except OSError:
        return None
    if info.st_uid not in (0, os.getuid()) or (info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
        return None
    try:
        return candidate.resolve()
    except OSError:
        return None


def find_agy_executable() -> Path | None:
    """安全探测本机 Google Antigravity CLI 可执行文件（优先使用已认证路径）。"""
    override = os.environ.get('AUTOLOOP_ANTIGRAVITY_EXECUTABLE')
    if override:
        return _valid_executable(Path(override))
    home = _owner_home()
    candidates = [
        home / '.local/share/autoloop/antigravity/agy',
        home / '.local/bin/agy',
        Path('/Applications/Gemini.app/Contents/Helpers/agy'),
        Path('/Applications/Antigravity.app/Contents/Resources/app/bin/agy'),
    ]
    which_hit = shutil.which('agy')
    if which_hit:
        candidates.append(Path(which_hit))
    for path in candidates:
        found = _valid_executable(path)
        if found is not None:
            return found
    return None


def _build_seatbelt(program: Path, staging: Path, private_dirs: tuple[Path, ...] = ()) -> str:
    home = _owner_home()
    blocked = [home / '.gemini' / name for name in (
        'agents', 'extensions', 'skills', 'AGENTS.md', 'GEMINI.md', 'settings.json',
    )] + [home / name for name in ('.agents', 'AGENTS.md', 'GEMINI.md')]
    blocked += [home / '.gemini/config' / name for name in (
        'agents', 'plugins', 'skills', 'hooks.json', 'mcp_config.json', 'rules', 'sidecars',
    )]
    blocked += [home / '.gemini/antigravity-cli' / name for name in (
        'settings.json', 'hooks.json', 'mcp_config.json', 'plugins', 'skills', 'rules', 'agents',
    )]
    blocked += [home / name for name in (
        'Documents', 'Desktop', 'Downloads', '.codex', '.ssh', '.aws', '.agent-autoloop',
        'Library/Application Support/Autoloop',
    )]
    return '\n'.join([
        '(version 1)', '(allow default)',
        '(deny process-exec)',
        f'(allow process-exec (literal {json.dumps(str(program))}) (literal "/usr/bin/security"))',
        *[f'(deny file-read* file-write* (subpath {json.dumps(str(p), ensure_ascii=False)}))' for p in blocked],
        *[f'(deny file-read* file-write* (subpath {json.dumps(str(p), ensure_ascii=False)}))' for p in private_dirs],
        f'(deny file-write* (literal {json.dumps(str(program))}))',
        f'(allow file-read* file-write* (subpath {json.dumps(str(staging), ensure_ascii=False)}))',
    ])


def _cli_env(staging: Path) -> dict[str, str]:
    return {
        'PATH': '/usr/bin:/bin',
        'HOME': str(_owner_home()),
        'TMPDIR': str(staging),
        'LANG': 'en_US.UTF-8',
    }


def parse_cli_models_output(raw_output: str) -> list[dict[str, str]]:
    """解析 `agy models` 输出（自动清洗旋转进度条和 ANSI 转义码）。"""
    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_line in str(raw_output or '').splitlines():
        segment = raw_line.split('\r')[-1]
        cleaned = _ANSI_RE.sub('', segment).strip()
        if not cleaned or cleaned.startswith(('Fetching', 'Model', '---')):
            continue
        parts = re.split(r'\t+|\s{2,}', cleaned, maxsplit=1)
        if len(parts) != 2:
            continue
        slug, label = parts[0].strip(), parts[1].strip()
        if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{1,63}', slug) or slug in seen:
            continue
        seen.add(slug)
        models.append({'slug': slug, 'label': label})
    return models


def list_cli_models(
    program: Path | None = None,
    *,
    timeout: float = 12.0,
    use_seatbelt: bool = True,
) -> list[dict[str, str]]:
    """查询当前本机 Antigravity 登录账号开放的模型清单（60 秒缓存）。"""
    exe = program or find_agy_executable()
    if exe is None:
        return []
    key = str(exe)
    cached = _MODEL_LIST_CACHE.get(key)
    if cached and time.monotonic() < cached[0]:
        return list(cached[1])
    with tempfile.TemporaryDirectory(prefix='autoloop-agy-models-') as tmp:
        staging = Path(tmp).resolve()
        cmd: list[str]
        if use_seatbelt and sys.platform == 'darwin' and _SANDBOX_EXEC.is_file():
            sb = staging / 'models.sb'
            sb.write_text(_build_seatbelt(exe, staging), encoding='utf-8')
            cmd = [str(_SANDBOX_EXEC), '-f', str(sb), str(exe), '--log-file', str(staging / 'cli.log'), 'models']
        else:
            cmd = [str(exe), '--log-file', str(staging / 'cli.log'), 'models']
        try:
            proc = subprocess.run(
                cmd,
                env=_cli_env(staging),
                cwd=staging,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=True,
            )
            models = parse_cli_models_output(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            models = []
    _MODEL_LIST_CACHE[key] = (time.monotonic() + (60.0 if models else 8.0), models)
    return list(models)


def choose_model_for_role(
    role: str,
    available_slugs: list[str] | tuple[str, ...],
    *,
    override: str | None = None,
) -> str:
    """按角色快慢分层从当前账号已解锁型号中自动选出最合适的 Antigravity 模型。"""
    slugs = [str(s).strip() for s in available_slugs if str(s or '').strip()]
    if override and (not slugs or override in slugs):
        return override
    prefs = ROLE_MODEL_PREFERENCES.get(role, ROLE_MODEL_PREFERENCES['capability_worker'])
    for candidate in prefs:
        if candidate in slugs:
            return candidate
    if slugs:
        return slugs[0]
    return override or prefs[0]


def _extract_usage(counts: Any) -> dict[str, int]:
    if not isinstance(counts, dict):
        return {}
    mapping = {
        'input_tokens': ('input_tokens',),
        'output_tokens': ('output_tokens',),
        'cache_read_tokens': ('cache_read_tokens', 'cached_input_tokens'),
        'thinking_tokens': ('thinking_tokens', 'reasoning_output_tokens'),
        'total_tokens': ('total_tokens',),
    }
    usage: dict[str, int] = {}
    for dst, sources in mapping.items():
        for src in sources:
            val = counts.get(src)
            if type(val) is int and val >= 0:
                usage[dst] = val
                break
    return usage


def _matches_schema(value: Any, schema: dict[str, Any]) -> bool:
    expected = schema.get('type')
    if expected == 'object':
        if not isinstance(value, dict):
            return False
        props = schema.get('properties') or {}
        required = set(schema.get('required') or ())
        if not required.issubset(value.keys()):
            return False
        if schema.get('additionalProperties') is False and not set(value.keys()).issubset(props.keys()):
            return False
        return all(_matches_schema(value[k], props[k]) for k in value if k in props)
    if expected == 'array':
        if not isinstance(value, list):
            return False
        item_schema = schema.get('items')
        return True if not isinstance(item_schema, dict) else all(_matches_schema(v, item_schema) for v in value)
    if expected == 'string':
        if not isinstance(value, str):
            return False
        enum = schema.get('enum')
        return True if not enum else value in enum
    if expected == 'boolean':
        return type(value) is bool
    if expected == 'integer':
        return type(value) is int
    return True


def _require_model_input_consent(allow_model_input: bool) -> None:
    if allow_model_input is not True:
        raise ValueError('Antigravity CLI 在线调用需要本次模型输入授权')


async def _terminate_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, OSError):
        os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(Exception):
        await asyncio.wait_for(process.wait(), timeout=2.0)


class AgyCliBackend:
    """用免 API Key 的本机 `agy` CLI 驱动全部 4 个 Antigravity Agent 与并发对比。"""

    def __init__(
        self,
        *,
        executable: Path | str | None = None,
        use_seatbelt: bool = True,
        model_overrides: dict[str, str] | None = None,
    ) -> None:
        self._explicit_exe = Path(executable) if executable else None
        self.use_seatbelt = bool(use_seatbelt)
        self.model_overrides = dict(model_overrides or {})
        self._available_slugs: list[str] | None = None

    @property
    def executable(self) -> Path | None:
        if self._explicit_exe is not None:
            return _valid_executable(self._explicit_exe)
        return find_agy_executable()

    def available_slugs(self) -> list[str]:
        if self._available_slugs is not None:
            return list(self._available_slugs)
        exe = self.executable
        if exe is None:
            return []
        models = list_cli_models(exe, use_seatbelt=self.use_seatbelt)
        self._available_slugs = [item['slug'] for item in models]
        return list(self._available_slugs)

    def resolve_model(self, role: str, model: str | None = None) -> str:
        override = model or self.model_overrides.get(role)
        return choose_model_for_role(role, self.available_slugs(), override=override)

    async def invoke_structured(
        self,
        *,
        role: str,
        prompt: str,
        schema: dict[str, Any],
        allow_model_input: bool = False,
        model: str | None = None,
        timeout_seconds: float = 90.0,
        hooks_bridge: SuperAgentHooksBridge | None = None,
        package_id: str = 'agy',
    ) -> AgyCliReceipt:
        """异步启动隔离的 agy CLI 进程，执行 stream-json 结构化对话并返回校验回执。"""
        _require_model_input_consent(allow_model_input)
        exe = self.executable
        if exe is None:
            raise AgyCliError('provider_unavailable', '本机未找到可用的 Google Antigravity CLI (agy)')

        chosen_model = self.resolve_model(role, model=model)
        packet = (json.dumps({'event': 'user', 'message': {'content': prompt}}, ensure_ascii=False) + '\n').encode('utf-8')
        if len(packet) > _MAX_PACKET_BYTES:
            raise AgyCliError('input_budget', '输入上下文超出 Antigravity 单轮上限')

        started = time.monotonic()
        deadline = started + max(10.0, float(timeout_seconds))
        with tempfile.TemporaryDirectory(prefix='autoloop-agy-cli-') as tmp:
            staging = Path(tmp).resolve()
            settings_path = staging / 'settings.json'
            settings_path.write_text(json.dumps(_CLI_STRICT_SETTINGS), encoding='utf-8')
            schema_path = staging / 'response.json'
            schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding='utf-8')

            base_args = [
                str(exe),
                '--settings', str(settings_path),
                '--sandbox',
                '--disable-slash-commands',
                '--model', chosen_model,
                '--print=',
                '--input-format', 'stream-json',
                '--output-format', 'stream-json',
                '--json-schema', str(schema_path),
                '--print-timeout', f'{max(10, int(timeout_seconds))}s',
                '--log-file', str(staging / 'cli.log'),
            ]
            if self.use_seatbelt and sys.platform == 'darwin' and _SANDBOX_EXEC.is_file():
                sb_path = staging / 'role.sb'
                sb_path.write_text(_build_seatbelt(exe, staging), encoding='utf-8')
                command = [str(_SANDBOX_EXEC), '-f', str(sb_path), *base_args]
            else:
                command = base_args

            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=str(staging),
                env=_cli_env(staging),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
                limit=1024 * 1024,
            )
            try:
                async def _read_event() -> dict[str, Any]:
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise AgyCliError('timeout', f'Antigravity CLI 角色 {role} 执行超时')
                        assert process.stdout is not None
                        raw_line = await asyncio.wait_for(process.stdout.readline(), timeout=remaining)
                        if not raw_line:
                            assert process.stderr is not None
                            err = (await process.stderr.read()).decode('utf-8', errors='replace')[:400]
                            raise AgyCliError('eof', f'Antigravity CLI 提前退出：{err or "无输出"}')
                        text = raw_line.decode('utf-8', errors='replace').strip()
                        if not text:
                            continue
                        try:
                            evt = json.loads(text)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(evt, dict) and evt.get('event') in ('init', 'step_update', 'result'):
                            return evt

                init_evt = await _read_event()
                if init_evt['event'] == 'result':
                    err_text = str((init_evt.get('result') or {}).get('error') or '')
                    if 'authentication' in err_text.lower() or 'login' in err_text.lower():
                        raise AgyCliError('auth_required', '请在本机 Google Antigravity 中确认登录后重试')
                    raise AgyCliError('init_failed', f'Antigravity CLI 初始化失败：{err_text[:200]}')

                cfg = init_evt.get('init') or {}
                if (cfg.get('cwd') != str(staging)
                        or cfg.get('model') != chosen_model
                        or cfg.get('permission_mode') != 'strict'
                        or cfg.get('json_schema') != schema):
                    raise AgyCliError('config_mismatch', 'Antigravity CLI 未按预期应用模型、严格权限或输出 Schema')
                conversation_id = str(init_evt.get('conversation_id') or '')
                if not conversation_id:
                    raise AgyCliError('invalid_protocol', 'Antigravity CLI 缺少 conversation_id')

                if hooks_bridge is not None:
                    hooks_bridge.record(package_id, role, 'agy_cli_init', f'Antigravity CLI 已启动 ({chosen_model})')

                assert process.stdin is not None
                process.stdin.write(packet)
                await process.stdin.drain()
                process.stdin.close()

                accum_usage: dict[str, int] = {}
                while True:
                    evt = await _read_event()
                    if evt['event'] == 'step_update':
                        step = evt.get('step_update') or {}
                        if (step.get('conversation_id') != conversation_id
                                or step.get('step_type') not in ('user_input', 'agent_response', 'checkpoint', 'finish')
                                or step.get('tool_info') or step.get('subagent_info')):
                            raise AgyCliError('unexpected_request', 'Antigravity CLI 请求了角色范围之外的工具')
                        step_usage = _extract_usage(step.get('usage'))
                        if step_usage and step.get('state') == 'DONE':
                            for k, v in step_usage.items():
                                accum_usage[k] = accum_usage.get(k, 0) + v
                        if hooks_bridge is not None and step.get('state') != 'ACTIVE':
                            hooks_bridge.record(package_id, role, 'agy_step', f'步骤更新：{step.get("step_type")}')
                        continue

                    result = evt.get('result') or {}
                    if result.get('conversation_id') != conversation_id:
                        raise AgyCliError('invalid_protocol', 'Antigravity CLI 返回了不匹配的会话回执')
                    if (result.get('status') != 'SUCCESS'
                            or not isinstance(result.get('structured_output'), dict)
                            or not _matches_schema(result['structured_output'], schema)):
                        raise AgyCliError('invalid_output', f'Antigravity CLI 返回无效结果：{result.get("status")}')
                    elapsed_ms = max(1, int((time.monotonic() - started) * 1000))
                    final_usage = _extract_usage(result.get('usage')) or accum_usage
                    return AgyCliReceipt(
                        role=role,
                        model=str(cfg.get('model') or chosen_model),
                        conversation_id=conversation_id,
                        structured_output=result['structured_output'],
                        usage=final_usage,
                        elapsed_ms=elapsed_ms,
                    )
            except asyncio.TimeoutError:
                raise AgyCliError('timeout', f'Antigravity CLI 角色 {role} 执行超时') from None
            finally:
                await _terminate_process_group(process)

    async def run_contrast_stance(
        self,
        stance: str,
        topic: str,
        context: dict[str, Any],
        *,
        allow_model_input: bool = False,
        model: str | None = None,
        timeout_seconds: float = 90.0,
    ) -> ContrastOption:
        """通过本机 agy CLI 运行单个对比立场（Builder 或 Challenger），供 asyncio.gather 并发调用。"""
        _require_model_input_consent(allow_model_input)
        role_key = 'spec_contrast_builder' if stance == 'builder' else 'spec_contrast_challenger'
        persona = (
            '你是务实落地架构师（Builder），主张改动最小、风险最低、交付最快的务实路线。'
            if stance == 'builder' else
            '你是独立高上限挑战架构师（Challenger），不附和默认做法，指出潜在暗坑并提出更具扩展性或体验上限的替代路线及具体反例。'
        )
        prompt = (
            f'{persona}\n'
            '严禁调用任何工具（不要读取文件、不要列目录、不要运行命令），仅基于下方输入用简洁中文填写 JSON Schema，core_claim 控制在 150 字以内。\n'
            f'决策断面主题：{topic}\n'
            f'工单目标：{context.get("goal_text", "")}\n'
            f'已查明背景：{context.get("recon_summary", "")}\n'
            f'关键约束：{context.get("constraints", "")}\n'
            f'请把 option_id 设为 "opt-{stance}"。'
        )
        receipt = await self.invoke_structured(
            role=role_key,
            prompt=prompt,
            schema=CONTRAST_OPTION_JSON_SCHEMA,
            allow_model_input=True,
            model=model,
            timeout_seconds=timeout_seconds,
            package_id=f'contrast-{stance}',
        )
        out = receipt.structured_output
        return ContrastOption(
            option_id=f'opt-{stance}',
            stance=stance,
            label=out.get('label') or ('务实落地路线' if stance == 'builder' else '高上限挑战路线'),
            core_claim=out.get('core_claim') or topic,
            tradeoff=out.get('tradeoff') or '待核对成本与取舍',
            biggest_risk=out.get('biggest_risk') or '待核对主要风险',
            mini_spec=out.get('mini_spec') or '',
            recommended=(stance == 'builder'),
            elapsed_ms=receipt.elapsed_ms,
        )

    async def run_worker_package(
        self,
        package: WorkPackageNode,
        bridge: SuperAgentHooksBridge,
        *,
        goal_text: str,
        allow_model_input: bool = False,
        confirmed_text: str = '',
        timeout_seconds: float = 120.0,
    ) -> dict[str, Any]:
        """通过本机 agy CLI 执行单个独占写入域工作包（支持多包真并行，由宿主复核落盘）。"""
        _require_model_input_consent(allow_model_input)
        prompt = (
            f'你是 Autoloop 的 Antigravity 并行执行者，负责工作包 {package.package_id}（{package.title}）。\n'
            '严禁调用任何工具（不要读取文件、不要列目录、不要运行命令），仅基于下方输入直接输出 JSON。\n'
            f'独占写入域：{", ".join(package.write_paths)}\n'
            f'验收关注点：{"；".join(package.acceptance_focus)}\n'
            f'工单目标：{goal_text}\n'
            f'已确认决策：{confirmed_text or "按默认推荐边界推进"}\n'
            '请严格按 JSON Schema 输出落盘方案摘要、计划修改文件、自测项与执行假设；若遇不可绕过的 L2 权限阻断填写 l2_blocker，否则留空字符串。'
        )
        receipt = await self.invoke_structured(
            role='capability_worker',
            prompt=prompt,
            schema=WORKER_OUTPUT_JSON_SCHEMA,
            allow_model_input=True,
            model=package.model_hint,
            timeout_seconds=timeout_seconds,
            hooks_bridge=bridge,
            package_id=package.package_id,
        )
        return {
            'package_id': package.package_id,
            'model': receipt.model,
            'conversation_id': receipt.conversation_id,
            'usage': receipt.usage,
            'elapsed_ms': receipt.elapsed_ms,
            **receipt.structured_output,
        }

    async def run_shadow_prewarm(
        self,
        dag: WorkPackageDAG,
        bridge: SuperAgentHooksBridge,
        *,
        goal_text: str,
        allow_model_input: bool = False,
        timeout_seconds: float = 90.0,
    ) -> list[str]:
        """与执行者并行启动影子取证 Verifier，提前生成边界验收检查单。"""
        _require_model_input_consent(allow_model_input)
        pkgs_desc = '；'.join(f'{p.package_id}({p.title}: {",".join(p.write_paths)})' for p in dag.packages)
        prompt = (
            '你是 Autoloop 只读影子取证验收者（Shadow Verifier）。\n'
            '严禁调用任何工具（不要读取文件、不要列目录、不要运行命令），仅基于下方输入直接输出 JSON。\n'
            f'工单目标：{goal_text}\n'
            f'并行工作包：{pkgs_desc}\n'
            '请提前列出 3~6 条最容易踩雷的独立验收检查项（checks）与高风险关注点（risk_focus），严格按 JSON Schema 输出。'
        )
        receipt = await self.invoke_structured(
            role='shadow_verifier',
            prompt=prompt,
            schema=SHADOW_PREWARM_JSON_SCHEMA,
            allow_model_input=True,
            timeout_seconds=timeout_seconds,
            hooks_bridge=bridge,
            package_id='shadow-verifier',
        )
        return [str(x) for x in (receipt.structured_output.get('checks') or []) if str(x).strip()]

    async def run_shadow_verify(
        self,
        dag: WorkPackageDAG,
        package_results: dict[str, dict[str, Any]],
        prewarm_checks: list[str],
        bridge: SuperAgentHooksBridge,
        *,
        goal_text: str,
        allow_model_input: bool = False,
        timeout_seconds: float = 90.0,
    ) -> ShadowVerifyReport:
        """工作包合流后启动影子取证复核，返回结构化验收结论。"""
        _require_model_input_consent(allow_model_input)
        compact_results = {
            pid: {
                'summary': res.get('summary', ''),
                'artifacts_planned': res.get('artifacts_planned', []),
                'self_checks': res.get('self_checks', []),
                'assumptions': res.get('assumptions', []),
            }
            for pid, res in package_results.items()
        }
        prompt = (
            '你是 Autoloop 只读影子取证验收者（Shadow Verifier）。\n'
            '严禁调用任何工具（不要读取文件、不要列目录、不要运行命令），仅基于下方输入直接输出 JSON。\n'
            f'工单目标：{goal_text}\n'
            f'已预热检查单：{json.dumps(prewarm_checks, ensure_ascii=False)}\n'
            f'各并行工作包交付回执：{json.dumps(compact_results, ensure_ascii=False)}\n'
            '请逐条核对交付回执是否覆盖目标与预热检查单，严格按 JSON Schema 输出验收结论。'
        )
        receipt = await self.invoke_structured(
            role='shadow_verifier',
            prompt=prompt,
            schema=SHADOW_VERIFY_JSON_SCHEMA,
            allow_model_input=True,
            timeout_seconds=timeout_seconds,
            hooks_bridge=bridge,
            package_id='shadow-verifier',
        )
        out = receipt.structured_output
        defects = list(out.get('blocking_defects') or [])
        return ShadowVerifyReport(
            passed=bool(out.get('passed')) and not defects,
            prewarm_checks_ready=list(prewarm_checks),
            evidence_summary=str(out.get('evidence_summary') or 'Antigravity 影子取证已完成'),
            blocking_defects=defects,
            assumption_warnings=[str(w) for w in (out.get('assumption_warnings') or [])],
            remediation_packages=list(dict.fromkeys(
                str(d.get('package_id') or '') for d in defects if d.get('package_id')
            )),
            verify_ms=receipt.elapsed_ms,
        )

    async def run_super_router_triage(
        self,
        *,
        goal_text: str,
        allow_model_input: bool = False,
        acceptance_text: str = '',
        recon_summary: str = '',
        timeout_seconds: float = 90.0,
        hooks_bridge: SuperAgentHooksBridge | None = None,
    ) -> AgyCliReceipt:
        """通过本机免 Key agy CLI 运行 Super-Router（自治评估与无冲突横向拆包）。"""
        _require_model_input_consent(allow_model_input)
        prompt = (
            '你是 Autoloop Super-Router（外层自治路由与确认架构师）。\n'
            '严禁调用任何工具（不要读取文件、不要列目录、不要运行命令），仅基于下方输入直接输出 JSON。\n'
            f'工单目标：{goal_text}\n'
            f'验收标准：{acceptance_text or "待锁定"}\n'
            f'静默只读预取背景：{recon_summary or "常规本地仓库"}\n'
            '请严格按 JSON Schema 输出：\n'
            '1) mandate_tier (L0/L1/L2)；2) 一句话 summary_line；\n'
            '3) 2~4 条具象 skeleton_preview；\n'
            '4) 1~4 个写入目录互不重叠的 parallel_packages；\n'
            '5) 最多 4 个真正承重墙级的 load_bearing_topics（可逆小事不要提问）。'
        )
        return await self.invoke_structured(
            role='super_router',
            prompt=prompt,
            schema=SUPER_ROUTER_TRIAGE_JSON_SCHEMA,
            allow_model_input=True,
            timeout_seconds=timeout_seconds,
            hooks_bridge=hooks_bridge,
            package_id='super-router',
        )

    async def run_steward_triage(
        self,
        *,
        allow_model_input: bool = False,
        return_annotations: list[str] | None = None,
        pr_audit_comments: list[dict[str, Any]] | None = None,
        team_stats: dict[str, Any] | None = None,
        timeout_seconds: float = 90.0,
        hooks_bridge: SuperAgentHooksBridge | None = None,
    ) -> AgyCliReceipt:
        """通过本机免 Key agy CLI 运行旁路 Steward 管家（PR 审计分流与退回规则沉淀）。"""
        _require_model_input_consent(allow_model_input)
        payload = {
            'return_annotations': list(return_annotations or [])[:12],
            'pr_audit_comments': list(pr_audit_comments or [])[:12],
            'team_stats_combos': ((team_stats or {}).get('combos') or [])[:6],
        }
        prompt = (
            '你是 Autoloop 异步自愈与复盘管家（Steward，纯只读旁路）。\n'
            '严禁调用任何工具（不要读取文件、不要列目录、不要运行命令），仅基于下方输入直接输出 JSON。\n'
            f'输入复盘材料：{json.dumps(payload, ensure_ascii=False)}\n'
            '请严格按 JSON Schema 输出：\n'
            '- auto_fix_defects：可直接在分支内快修的明确代码/边界缺陷；\n'
            '- human_tradeoffs：必须交由用户拍板的产品或方向取舍；\n'
            '- candidate_rules：高频退回批注提炼出的候选默认规则（仅建议不擅改）；\n'
            '- routing_recommendation：结合近 30 天小队统计的一句话默认路由建议。'
        )
        return await self.invoke_structured(
            role='steward',
            prompt=prompt,
            schema=STEWARD_TRIAGE_JSON_SCHEMA,
            allow_model_input=True,
            timeout_seconds=timeout_seconds,
            hooks_bridge=hooks_bridge,
            package_id='steward',
        )
