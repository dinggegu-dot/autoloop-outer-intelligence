"""统一 Antigravity CLI 驱动（零 API Key，复用本机 Ultra 5x 登录 + WP0 实测单层 Seatbelt）。

同时覆盖三种平权模式：
- structured-only：纯结构化推理（接单 / 验收设计 / 协调 / 管家），全禁工具；
- workspace-ro：大仓库自主只读检索（顾问 / 独立复核），脱离 180KB 上限并自动采集真实读档证据；
- workspace-rw：大仓库满血多轮改代码 + 沙箱跑测试（执行者 / 负责人），单层 S2 Seatbelt 防止越界与嵌套冲突。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import selectors
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from superagent.goal_app_server import GoalAppServerError, _Connection, _result_matches, _supervise, _uuid
from .base import (
    AGY_RUNTIME,
    MODE_STRUCTURED_ONLY,
    MODE_WORKSPACE_RO,
    MODE_WORKSPACE_RW,
    SAFE_MODEL_SLUG_RE,
    DriverError,
    DriverProbe,
    DriverRequest,
    RuntimeDriver,
)


_SANDBOX_EXEC = Path('/usr/bin/sandbox-exec')
_CODESIGN_EXEC = Path('/usr/bin/codesign')
_STAGING_ROOT = Path('/private/tmp')
_MAX_PROMPT_PACKET_BYTES = 256_000
_ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
_EFFORT_SUFFIXES = ('low', 'medium', 'high', 'xhigh', 'max')
_BLOCKED_LOCAL_PORTS = (8765, 8766, 8767, 64308, 64309, 8876)
_PARTIAL_READ_PARAM_KEYS = frozenset({
    'StartLine', 'EndLine', 'ByteOffset', 'start_line', 'end_line', 'offset', 'limit', 'line_start', 'line_end',
})

# 已知 Google Antigravity 模型的友好中文展示名；未在表中的新解锁模型会自动动态生成友好名。
KNOWN_GOOGLE_MODEL_LABELS: dict[str, str] = {
    'gemini-4-neon': 'Gemini 4 Neon',
    'gemini-4-carbon': 'Gemini 4 Carbon',
    'gemini-4-hydrogen': 'Gemini 4 Hydrogen',
    'claude-sonnet-5-5': 'Claude Sonnet 5.5（Thinking）',
    'claude-opus-5-5': 'Claude Opus 5.5（Thinking）',
    'gemini-4-argon': 'Gemini 4 Argon',
    'gemini-3.8-flash': 'Gemini 3.8 Flash',
    'gpt-oss-120b': 'GPT-OSS 120B',
    'claude-sonnet-4-6': 'Claude Sonnet 4.6（Thinking）',
    'claude-opus-4-6': 'Claude Opus 4.6（Thinking）',
}

# 各模式在流式回执层额外白名单校验，防止任何越权网络/浏览器/MCP 工具混入。
_RO_ALLOWED_TOOLS = frozenset({
    'read_file', 'view_file', 'grep_search', 'find_by_name', 'list_dir', 'finish',
})
_RW_ALLOWED_TOOLS = _RO_ALLOWED_TOOLS | frozenset({
    'edit_file', 'write_file', 'write_to_file', 'replace_file_content',
    'multi_replace_file_content', 'sed_file', 'run_command', 'command_status',
    'send_command_input',
})
_DISALLOWED_TOOL_PREFIXES = ('browser_', 'open_browser', 'read_browser', 'click_browser', 'capture_browser')
_DISALLOWED_TOOLS = frozenset({
    'read_url_content', 'execute_url', 'search_web', 'call_mcp_tool', 'read_resource',
    'list_resources', 'search_marketplace', 'generate_image', 'run_workflow',
    'ask_custom_permission', 'delete_knowledge', 'schedule',
})

_model_cache: dict[tuple[Path, int, int, int], tuple[float, dict[str, Any]]] = {}
_codesign_cache: dict[tuple[Path, int, int, int], bool] = {}
_cache_lock = threading.Lock()


def _owner_home() -> Path:
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _trusted_binary(candidate: Path) -> Path | None:
    if not candidate.is_absolute() or '..' in candidate.parts:
        return None
    try:
        resolved = candidate.resolve(strict=True)
        info = resolved.stat()
        parent_info = resolved.parent.stat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or not os.access(resolved, os.X_OK):
        return None
    if info.st_uid not in (0, os.getuid()):
        return None
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH | stat.S_ISUID | stat.S_ISGID):
        return None
    # 拒绝直接放在 /tmp 或同组/全局可写目录中的二进制文件
    if parent_info.st_uid not in (0, os.getuid()) or (parent_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
        return None
    for ancestor in resolved.parents:
        try:
            a_info = ancestor.stat()
        except OSError:
            return None
        if a_info.st_uid not in (0, os.getuid()):
            return None
        if (a_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)) and not (a_info.st_mode & stat.S_ISVTX):
            return None
    return resolved


def find_agy_executable(explicit: Path | str | None = None) -> Path | None:
    """按优先级探测本机受信任的 Antigravity CLI 可执行文件。"""
    if sys.platform != 'darwin' or not _SANDBOX_EXEC.is_file():
        return None
    override = explicit if explicit is not None else os.environ.get('AUTOLOOP_ANTIGRAVITY_EXECUTABLE')
    if override:
        return _trusted_binary(Path(override))
    candidates = (
        _owner_home() / '.local/share/autoloop/antigravity/agy',
        Path('/Applications/Gemini.app/Contents/Helpers/agy'),
        Path('/Applications/Antigravity.app/Contents/Resources/app/bin/agy'),
    )
    for path in candidates:
        found = _trusted_binary(path)
        if found is not None:
            return found
    return None


def verify_google_codesign(candidate: Path) -> bool:
    """校验 macOS Apple 信任链 + Google Team ID (EQHXZ8M8AV) + 官方 CLI 标识（cli 或 agy）。"""
    if sys.platform != 'darwin' or not _CODESIGN_EXEC.is_file():
        return False
    try:
        info = candidate.stat()
    except OSError:
        return False
    key = (candidate, info.st_dev, info.st_ino, info.st_ctime_ns)
    with _cache_lock:
        if key in _codesign_cache:
            return _codesign_cache[key]
    requirement = (
        'anchor apple generic and (identifier "cli" or identifier "agy")'
        ' and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
        ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
        ' and certificate leaf[subject.OU] = "EQHXZ8M8AV"'
    )
    try:
        verified = subprocess.run(
            [str(_CODESIGN_EXEC), '--verify', '--strict', '--all-architectures',
             '--test-requirement', f'={requirement}', '--', str(candidate)],
            env={'PATH': '/usr/bin:/bin'},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
        ok = verified.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    with _cache_lock:
        _codesign_cache[key] = ok
    return ok


def _friendly_model_label(base_slug: str, raw_label: str = '') -> str:
    if base_slug in KNOWN_GOOGLE_MODEL_LABELS:
        return KNOWN_GOOGLE_MODEL_LABELS[base_slug]
    cleaned = re.sub(r'\s*\((?:Low|Medium|High|XHigh|Max|Thinking)\)\s*$', '', raw_label or '', flags=re.IGNORECASE).strip()
    if cleaned:
        return cleaned
    return ' '.join(part.capitalize() for part in base_slug.replace('_', '-').split('-'))


def parse_agy_models_output(raw_output: str) -> dict[str, Any]:
    """动态解析 `agy models` 输出，支持已知模型与未来账号新解锁的任意合法模型。"""
    raw_entries: list[tuple[str, str]] = []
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
        if not SAFE_MODEL_SLUG_RE.fullmatch(slug) or slug in seen:
            continue
        seen.add(slug)
        raw_entries.append((slug, label))

    models: dict[str, str] = {}
    efforts_map: dict[str, dict[str, str]] = {}
    for slug, label in raw_entries:
        matched_effort = None
        base_slug = slug
        for suffix in _EFFORT_SUFFIXES:
            if slug.endswith(f'-{suffix}') and len(slug) > len(suffix) + 1:
                base_slug = slug[:-(len(suffix) + 1)]
                matched_effort = suffix
                break
        if matched_effort is None and slug.endswith('-thinking') and len(slug) > len('-thinking') + 1:
            base_slug = slug[:-len('-thinking')]
            matched_effort = 'auto'
        elif matched_effort is None:
            matched_effort = 'auto'
        if not SAFE_MODEL_SLUG_RE.fullmatch(base_slug):
            continue
        models.setdefault(base_slug, _friendly_model_label(base_slug, label))
        efforts_map.setdefault(base_slug, {})[matched_effort] = slug

    # 统一排序推理强度，保证下拉选项顺序一致
    order = {name: idx for idx, name in enumerate((*_EFFORT_SUFFIXES, 'auto'))}
    ordered_efforts: dict[str, dict[str, str]] = {
        model: dict(sorted(mapping.items(), key=lambda kv: order.get(kv[0], 99)))
        for model, mapping in efforts_map.items()
    }
    return {
        'models': models,
        'efforts': ordered_efforts,
        'raw_slugs': [slug for slug, _ in raw_entries],
    }


def _sensitive_home_paths(home: Path) -> list[Path]:
    paths = [
        home / 'Documents',
        home / 'Desktop',
        home / 'Downloads',
        home / '.ssh',
        home / '.aws',
        home / '.codex',
        home / '.agent-autoloop',
        home / '.gitconfig',
        home / '.git-credentials',
        home / '.netrc',
        home / '.npmrc',
        home / '.config',
        home / 'Library/CloudStorage',
        home / 'Library/Application Support/Autoloop',
    ]
    paths += [home / '.gemini' / name for name in (
        'agents', 'extensions', 'skills', 'AGENTS.md', 'GEMINI.md', 'settings.json',
    )]
    paths += [home / name for name in ('.agents', 'AGENTS.md', 'GEMINI.md')]
    paths += [home / '.gemini/config' / name for name in (
        'agents', 'plugins', 'skills', 'hooks.json', 'mcp_config.json', 'rules', 'sidecars',
    )]
    paths += [home / '.gemini/antigravity-cli' / name for name in (
        'settings.json', 'hooks.json', 'mcp_config.json', 'plugins', 'skills', 'rules', 'agents',
    )]
    return paths


def _is_broad_system_root(path: Path) -> bool:
    return path in {
        Path('/'), Path('/tmp'), Path('/private'), Path('/private/tmp'),
        Path('/var'), Path('/private/var'), Path('/private/var/folders'),
    }


def _blocked_ports() -> tuple[int, ...]:
    ports = set(_BLOCKED_LOCAL_PORTS)
    for key in ('AUTOLOOP_CANARY_BOARD_PORT', 'AUTOLOOP_CANARY_HUB_PORT', 'AUTOLOOP_WORKBENCH_PORT'):
        raw = os.environ.get(key, '').strip()
        if raw.isdecimal() and 1 <= int(raw) <= 65535:
            ports.add(int(raw))
    return tuple(sorted(ports))


def build_single_seatbelt_policy(
    program: Path,
    staging: Path,
    *,
    workspace: Path | None = None,
    mode: str = MODE_STRUCTURED_ONLY,
    private_directories: tuple[Path, ...] = (),
    extra_denied_paths: tuple[Path, ...] = (),
) -> str:
    """WP0 实测验证 + 审计加固的 S2 单层 Seatbelt 策略（last-match-wins 严格分层）。"""
    home = _owner_home()
    resolved_staging = Path(staging).resolve()
    resolved_workspace = Path(workspace).resolve() if workspace is not None else None
    staging_ancestors = {resolved_staging, *resolved_staging.parents}
    broad_denied: list[Path] = [*_sensitive_home_paths(home)]
    for raw in private_directories:
        resolved = Path(raw).resolve()
        if _is_broad_system_root(resolved) or resolved in staging_ancestors:
            continue
        broad_denied.append(resolved)
    explicit_denied = [Path(p).resolve() for p in extra_denied_paths]

    def lit(path: Path) -> str:
        return json.dumps(str(path), ensure_ascii=False)

    ports = _blocked_ports()
    rules = [
        '(version 1)',
        '(allow default)',
        # 1. 全局默认禁写（阻断 /opt/homebrew、/Applications、/usr/local、/Volumes、/private/var/tmp、$HOME、/tmp 等全部宿主路径）
        '(deny file-write*)',
        # 2. 仅放行系统空设备与 agy OAuth/日志运行目录；仅在 RW 终端模式放行 agentapi 辅助目录
        '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (literal "/dev/tty") (literal "/dev/dtracehelper"))',
        f'(allow file-write* (subpath {lit(home / ".gemini/antigravity")}))',
        f'(allow file-write* (subpath {lit(home / ".gemini/antigravity-cli/logs")}))',
    ]
    if mode == MODE_WORKSPACE_RW:
        rules.append('(allow file-write* (literal "/dev/ptmx") (regex #"^/dev/ttys[0-9]+$"))')
        rules.append(f'(allow file-write* (subpath {lit(home / ".gemini/antigravity-cli/bin")}))')
    # 3. 个人敏感目录、凭据与其他工单账本读写全禁（位于工作区授权之前）
    rules.extend(f'(deny file-read* file-write* (subpath {lit(p)}))' for p in broad_denied)
    # 4. 显式授予当前工单工作区权限（使位于 Autoloop/runtime 或 output_dir/materials 内的工作区可读/写）
    if mode == MODE_WORKSPACE_RW:
        assert resolved_workspace is not None
        rules.append(f'(allow file-read* file-write* (subpath {lit(resolved_workspace)}))')
    else:
        if resolved_workspace is not None:
            rules.append(f'(allow file-read* (subpath {lit(resolved_workspace)}))')
            rules.append(f'(deny file-write* (subpath {lit(resolved_workspace)}))')
        rules.append('(deny process-exec)')
        rules.append(f'(allow process-exec (literal {lit(program)}) (literal "/usr/bin/security"))')
    # 5. 调用方显式禁读路径放在工作区授权之后，确保工作区内部的受保护路径仍被强制拦截
    rules.extend(f'(deny file-read* file-write* (subpath {lit(p)}))' for p in explicit_denied)
    # 6. 最后放行本轮专属 staging 目录，确保即使位于 /private/tmp 也不会被前置拒绝规则覆盖
    rules.append(f'(allow file-read* file-write* (subpath {lit(resolved_staging)}))')
    # 7. 永远禁止改写 agy 二进制本身
    rules.append(f'(deny file-write* (literal {lit(program)}))')
    # 8. 网络隔离：禁止对外网卡监听，仅放行 agy 内置语言服务器的 localhost 临时端口，并封锁工作台与中台端口
    rules.append('(deny network-inbound)')
    rules.append('(deny network-bind)')
    rules.append('(allow network-bind (local ip "localhost:*"))')
    rules.append('(allow network-inbound (local ip "localhost:*"))')
    rules.extend(f'(deny network-outbound (remote tcp "*:{port}"))' for port in ports)
    rules.extend(f'(deny network-bind (local tcp "*:{port}"))' for port in ports)
    rules.extend(f'(deny network-inbound (local tcp "*:{port}"))' for port in ports)
    return '\n'.join(rules)


def _mode_settings(mode: str, workspace: Path | None) -> tuple[dict[str, Any], list[str]]:
    base = {
        'allowNonWorkspaceAccess': False,
        'disableSlashCommands': True,
        'useG1Credits': False,
        'enableTerminalSandbox': False,
        'trustedWorkspaces': [str(workspace)] if workspace is not None else [],
    }
    if mode == MODE_STRUCTURED_ONLY:
        settings = {
            **base,
            'agentMode': '',
            'toolPermission': 'strict',
            'permissions': {
                'allow': [],
                'ask': [],
                'deny': [
                    'command(*)', 'unsandboxed(*)', 'read_file(*)', 'write_file(*)',
                    'read_url(*)', 'execute_url(*)', 'mcp(*)',
                ],
            },
        }
        return settings, []
    if mode == MODE_WORKSPACE_RO:
        settings = {
            **base,
            'agentMode': 'plan',
            'toolPermission': 'always-proceed',
            'permissions': {
                'allow': ['read_file(*)'],
                'ask': [],
                'deny': [
                    'write_file(*)', 'command(*)', 'unsandboxed(*)',
                    'read_url(*)', 'execute_url(*)', 'mcp(*)',
                ],
            },
        }
        return settings, []
    # MODE_WORKSPACE_RW
    settings = {
        **base,
        'agentMode': 'accept-edits',
        'toolPermission': 'always-proceed',
        'permissions': {
            'allow': ['read_file(*)', 'write_file(*)', 'command(*)'],
            'ask': [],
            'deny': ['read_url(*)', 'execute_url(*)', 'mcp(*)'],
        },
    }
    return settings, ['--mode', 'accept-edits']


def _cli_env(staging: Path, *, mode: str) -> dict[str, str]:
    path_env = '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin' if mode == MODE_WORKSPACE_RW else '/usr/bin:/bin'
    return {
        'PATH': path_env,
        'HOME': str(_owner_home()),
        'TMPDIR': str(staging),
        'LANG': 'en_US.UTF-8',
        'PYTHONDONTWRITEBYTECODE': '1',
    }


def _relative_workspace_path(raw_path: Any, workspace: Path | None) -> str | None:
    if not isinstance(raw_path, str) or not raw_path.strip() or workspace is None:
        return None
    try:
        candidate = Path(raw_path)
        resolved = candidate.resolve(strict=True) if candidate.is_absolute() else (workspace / candidate).resolve(strict=True)
        rel = resolved.relative_to(workspace)
        if not resolved.is_file():
            return None
        return rel.as_posix()
    except (OSError, ValueError):
        return None


def _tool_is_allowed(tool_name: str, mode: str) -> bool:
    if not tool_name:
        return False
    if tool_name in _DISALLOWED_TOOLS or tool_name.startswith(_DISALLOWED_TOOL_PREFIXES):
        return False
    if mode == MODE_STRUCTURED_ONLY:
        return False
    if mode == MODE_WORKSPACE_RO:
        return tool_name in _RO_ALLOWED_TOOLS
    if mode == MODE_WORKSPACE_RW:
        return tool_name in _RW_ALLOWED_TOOLS
    return False


class AgyDriver(RuntimeDriver):
    """统一 Antigravity CLI 驱动实现。"""

    runtime = AGY_RUNTIME
    label = 'Google Antigravity'
    provider = 'google'

    def __init__(self, *, executable: Path | str | None = None, require_codesign: bool = True) -> None:
        self._explicit = executable
        self._require_codesign = require_codesign

    def executable(self) -> Path | None:
        exe = find_agy_executable(self._explicit)
        if exe is None:
            return None
        if self._require_codesign and not verify_google_codesign(exe):
            return None
        return exe

    def _discover_raw(self) -> dict[str, Any]:
        program = self.executable()
        if program is None:
            return {'models': {}, 'efforts': {}, 'raw_slugs': []}
        try:
            info = program.stat()
        except OSError:
            return {'models': {}, 'efforts': {}, 'raw_slugs': []}
        cache_key = (program, info.st_dev, info.st_ino, info.st_ctime_ns)
        now = time.monotonic()
        with _cache_lock:
            cached = _model_cache.get(cache_key)
            if cached is not None and now < cached[0]:
                return cached[1]
        with tempfile.TemporaryDirectory(prefix='autoloop-agy-models-', dir=_STAGING_ROOT) as temporary:
            staging = Path(temporary).resolve()
            policy_path = staging / 'models.sb'
            policy_path.write_text(
                build_single_seatbelt_policy(program, staging, mode=MODE_STRUCTURED_ONLY),
                encoding='utf-8',
            )
            try:
                listing = subprocess.run(
                    [str(_SANDBOX_EXEC), '-f', str(policy_path), str(program),
                     '--log-file', str(staging / 'cli.log'), 'models'],
                    env=_cli_env(staging, mode=MODE_STRUCTURED_ONLY),
                    cwd=staging,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=True,
                )
                parsed = parse_agy_models_output(listing.stdout)
            except (OSError, subprocess.SubprocessError):
                parsed = {'models': {}, 'efforts': {}, 'raw_slugs': []}
        ttl = 60.0 if parsed['models'] else 8.0
        with _cache_lock:
            _model_cache[cache_key] = (time.monotonic() + ttl, parsed)
        return parsed

    def discover_models(self) -> dict[str, dict[str, str]]:
        return self._discover_raw()['efforts']

    def probe(self) -> DriverProbe:
        raw_exe = find_agy_executable(self._explicit)
        if raw_exe is None:
            return DriverProbe(
                runtime=self.runtime,
                label=self.label,
                provider=self.provider,
                installed=False,
                available=False,
                signed_verified=False,
                sandbox_strategy='single_seatbelt',
                unavailable_models={
                    k: v for k, v in KNOWN_GOOGLE_MODEL_LABELS.items()
                    if k in ('gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen', 'claude-sonnet-5-5', 'claude-opus-5-5')
                },
                capabilities={
                    'structured_only': True,
                    'workspace_ro': True,
                    'workspace_rw': True,
                    'large_repo_native': True,
                    'zero_api_key': True,
                },
                status_hint='未检测到本机 Antigravity CLI（~/.local/share/autoloop/antigravity/agy）。',
            )
        signed = verify_google_codesign(raw_exe)
        core_known = ('gemini-4-neon', 'gemini-4-carbon', 'gemini-4-hydrogen', 'claude-sonnet-5-5', 'claude-opus-5-5')
        if self._require_codesign and not signed:
            return DriverProbe(
                runtime=self.runtime,
                label=self.label,
                provider=self.provider,
                installed=True,
                available=False,
                signed_verified=False,
                sandbox_strategy='single_seatbelt',
                unavailable_models={m: KNOWN_GOOGLE_MODEL_LABELS[m] for m in core_known},
                capabilities={
                    'structured_only': True,
                    'workspace_ro': True,
                    'workspace_rw': True,
                    'large_repo_native': True,
                    'zero_api_key': True,
                },
                status_hint='已找到 Antigravity CLI，但未通过 Apple 开发者签名校验（EQHXZ8M8AV）。',
            )
        discovered = self._discover_raw()
        models = discovered['models']
        efforts = {m: tuple(e.keys()) for m, e in discovered['efforts'].items()}
        unavailable = {m: KNOWN_GOOGLE_MODEL_LABELS[m] for m in core_known if m not in models}
        available = bool(models)
        hint = (
            f'已连接本机 Antigravity CLI（免 API Key · 已解锁 {len(models)} 个模型 · S2 单层沙箱）'
            if available else
            '已找到 Antigravity CLI，但当前未读到可用模型，请确认本机登录状态后刷新。'
        )
        return DriverProbe(
            runtime=self.runtime,
            label=self.label,
            provider=self.provider,
            installed=True,
            available=available,
            signed_verified=signed,
            sandbox_strategy='single_seatbelt',
            models=models,
            model_efforts=efforts,
            unavailable_models=unavailable,
            capabilities={
                'structured_only': True,
                'workspace_ro': True,
                'workspace_rw': True,
                'large_repo_native': True,
                'zero_api_key': True,
            },
            status_hint=hint,
        )

    def _resolve_model_flags(self, model: str, effort: str) -> tuple[list[str], str | None]:
        efforts = self.discover_models()
        cli_slug = (efforts.get(model) or {}).get(effort)
        if effort == 'auto':
            if cli_slug is None:
                # 若账号中直接存在同名 slug 则放行，否则提示不可用
                raw_slugs = self._discover_raw().get('raw_slugs', [])
                if model in raw_slugs:
                    cli_slug = model
                else:
                    raise DriverError('provider_unavailable', f'当前 Antigravity 账号未解锁模型 {model}')
            return ['--model', cli_slug], cli_slug
        return ['--model', model, '--effort', effort], None

    def invoke(self, request: DriverRequest) -> dict[str, Any]:
        request.validate()
        program = self.executable()
        if program is None:
            raise DriverError('provider_unavailable', '本机的 Google Antigravity CLI 暂不可用')
        workspace = Path(request.workspace).resolve(strict=True) if request.workspace else None
        output_dir = Path(request.output_dir).resolve(strict=True)
        evidence: dict[str, Any] = {
            'driver': self.runtime,
            'requested_model': request.model,
            'effort': request.effort,
            'mode': request.mode,
            'sandbox': 'workspace-write' if request.mode == MODE_WORKSPACE_RW else 'read-only',
            'sandbox_strategy': 'single_seatbelt',
            'started_ns': time.time_ns(),
            'usage': None,
            'tools': [],
        }
        try:
            model_flags, cli_model = self._resolve_model_flags(request.model, request.effort)
            prompt_text = request.prompt
            if request.system_instruction:
                prompt_text = f'{request.system_instruction}\n\n{prompt_text}'
            packet = (json.dumps({'event': 'user', 'message': {'content': prompt_text}}, ensure_ascii=False) + '\n').encode('utf-8')
            if len(packet) > _MAX_PROMPT_PACKET_BYTES:
                raise DriverError('input_budget', '单轮提示词超出安全大小上限')

            with tempfile.TemporaryDirectory(prefix='autoloop-agy-run-', dir=_STAGING_ROOT) as temporary:
                staging = Path(temporary).resolve()
                settings, extra_flags = _mode_settings(request.mode, workspace)
                settings_path = staging / 'settings.json'
                settings_path.write_text(json.dumps(settings, ensure_ascii=False), encoding='utf-8')
                schema_path = staging / 'response.json'
                schema_path.write_text(json.dumps(request.schema, ensure_ascii=False), encoding='utf-8')
                policy_path = staging / 'role.sb'
                private_root = output_dir if _is_broad_system_root(output_dir.parent) else output_dir.parent
                policy_path.write_text(
                    build_single_seatbelt_policy(
                        program,
                        staging,
                        workspace=workspace,
                        mode=request.mode,
                        private_directories=(private_root,),
                        extra_denied_paths=tuple(request.extra_denied_paths),
                    ),
                    encoding='utf-8',
                )
                remaining = int(request.deadline - time.monotonic())
                if remaining <= 0:
                    raise DriverError('timeout', 'Antigravity 角色调用已超过时限')

                cwd = workspace if workspace is not None else staging
                command = [
                    str(_SANDBOX_EXEC), '-f', str(policy_path), str(program),
                    '--settings', str(settings_path),
                    '--disable-slash-commands',
                    *model_flags,
                    '--print=',
                    '--input-format', 'stream-json',
                    '--output-format', 'stream-json',
                    '--json-schema', str(schema_path),
                    '--print-timeout', f'{remaining}s',
                    '--log-file', str(staging / 'cli.log'),
                    *extra_flags,
                ]
                env = _cli_env(staging, mode=request.mode)
                with tempfile.TemporaryDirectory(prefix='role-antigravity-', dir=output_dir) as record_dir:
                    with _supervise(command, output_dir, Path(record_dir), env, cwd=cwd) as (process, check, sample):
                        with selectors.DefaultSelector() as streams:
                            reply = self._exchange(
                                _Connection(process, streams, check, sample),
                                cwd=cwd,
                                workspace=workspace,
                                mode=request.mode,
                                model=request.model,
                                cli_model=cli_model,
                                schema=request.schema,
                                packet=packet,
                                deadline=request.deadline,
                                launch_gate=request.launch_gate,
                                evidence=evidence,
                            )
        except GoalAppServerError as exc:
            exc.evidence.update(evidence, ended_ns=time.time_ns(), failure_code=exc.code)
            raise
        except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
            raise DriverError(
                'process_error', '无法启动 Antigravity CLI 或解析运行回执',
                evidence=dict(evidence, ended_ns=time.time_ns()),
            ) from None
        return dict(evidence, result=reply, ended_ns=time.time_ns())

    def _exchange(
        self,
        connection: _Connection,
        *,
        cwd: Path,
        workspace: Path | None,
        mode: str,
        model: str,
        cli_model: str | None,
        schema: dict[str, Any],
        packet: bytes,
        deadline: float,
        launch_gate: Any,
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        init = connection.read_event(deadline, lambda ev: ev.get('event') in ('init', 'step_update', 'result'))
        if init['event'] == 'result' and 'authentication' in str((init.get('result') or {}).get('error', '')).lower():
            raise DriverError('auth_required', '请在本机 Google Antigravity 中确认登录后重试')
        config = init.get('init') or {}
        expected_perm = 'strict' if mode == MODE_STRUCTURED_ONLY else 'always-proceed'
        if (init['event'] != 'init'
                or config.get('cwd') != str(cwd)
                or config.get('model') != (cli_model or model)
                or config.get('permission_mode') != expected_perm
                or config.get('json_schema') != schema):
            raise DriverError('config_mismatch', 'Antigravity CLI 未应用已批准的角色沙箱配置')
        session = _uuid(init.get('conversation_id'))
        evidence.update(session=session, model=model, approval_policy=expected_perm)
        connection.send(packet, deadline, gate=launch_gate)
        connection.process.stdin.close()

        recorded_reads: dict[str, str] = {}
        tool_events: list[dict[str, Any]] = []

        while True:
            event = connection.read_event(deadline, lambda ev: ev.get('event') in ('init', 'step_update', 'result'))
            if event['event'] == 'step_update':
                step = event.get('step_update') or {}
                if step.get('conversation_id') != session:
                    raise DriverError('invalid_protocol', 'Antigravity 返回了无关会话的事件')
                step_type = step.get('step_type')
                if step_type in ('user_input', 'agent_response', 'checkpoint', 'finish'):
                    if step.get('tool_info') or step.get('subagent_info'):
                        raise DriverError('unexpected_request', 'Antigravity 在非工具步骤返回了意外工具信息')
                    continue
                if step_type == 'subagent':
                    raise DriverError('unexpected_request', 'Antigravity 单轮角色调用禁止隐式启动子 Agent')
                if step_type == 'tool':
                    tool_info = step.get('tool_info') or {}
                    tool_name = str(tool_info.get('name') or '')
                    if not _tool_is_allowed(tool_name, mode):
                        raise DriverError('unexpected_request', f'Antigravity 请求了当前角色未授权的工具：{tool_name}')
                    # 仅记录已完成（含 output 或 error）的工具步骤，避免重复记录 start/end
                    if 'output' in tool_info or 'error' in tool_info:
                        err_val = tool_info.get('error')
                        status_val = str(tool_info.get('status') or '').strip().lower()
                        succeeded = (not err_val) and (status_val not in ('failed', 'error', 'denied', 'cancelled', 'canceled'))
                        params = tool_info.get('parameters') or {}
                        entry: dict[str, Any] = {
                            'name': f'antigravity_{tool_name}',
                            'tool_name': tool_name,
                            'settled': True,
                            'paired': True,
                            'status': 'completed' if succeeded else 'failed',
                            'exit_code': 0 if succeeded else 1,
                        }
                        is_partial_read = isinstance(params, dict) and any(
                            params.get(key) is not None for key in _PARTIAL_READ_PARAM_KEYS
                        )
                        if tool_name in ('read_file', 'view_file') and succeeded and not is_partial_read and isinstance(params, dict):
                            rel = _relative_workspace_path(params.get('Path') or params.get('path') or params.get('AbsolutePath'), workspace)
                            if rel is not None and workspace is not None:
                                try:
                                    digest = hashlib.sha256((workspace / rel).read_bytes()).hexdigest()
                                    recorded_reads[rel] = digest
                                    entry['candidate_reads'] = [{'path': rel, 'sha256': digest}]
                                except OSError:
                                    pass
                        elif tool_name == 'run_command' and isinstance(params, dict):
                            cmd_str = str(params.get('CommandLine') or params.get('command') or '')
                            entry['command_preview'] = cmd_str[:160]
                        elif tool_name in ('edit_file', 'write_file', 'write_to_file', 'replace_file_content', 'multi_replace_file_content') and isinstance(params, dict):
                            rel = _relative_workspace_path(params.get('Path') or params.get('TargetFile') or params.get('path'), workspace)
                            if rel is not None:
                                entry['path'] = rel
                        tool_events.append(entry)
                    continue
                raise DriverError('unexpected_request', f'Antigravity 返回了不支持的步骤类型：{step_type}')

            result = event.get('result') or {}
            if event['event'] != 'result' or result.get('conversation_id') != session:
                raise DriverError('invalid_protocol', 'Antigravity 返回了无关的会话结果')
            reply = result.get('structured_output')
            if result.get('status') != 'SUCCESS' or not _result_matches(reply, schema):
                err_msg = str(result.get('error') or '')
                if 'authentication' in err_msg.lower() or 'login' in err_msg.lower():
                    raise DriverError('auth_required', '请在本机 Google Antigravity 中确认登录后重试')
                if 'rate' in err_msg.lower() or 'quota' in err_msg.lower() or '429' in err_msg:
                    raise DriverError('rate_limit', 'Google Antigravity 当前触发限流或额度限制，请稍后重试')
                raise DriverError('invalid_output', 'Antigravity 未返回符合要求的结构化结果')
            counts = result.get('usage') or {}
            usage = {key: counts[source] for key, source in {
                'input_tokens': 'input_tokens',
                'output_tokens': 'output_tokens',
                'cached_input_tokens': 'cache_read_tokens',
                'reasoning_output_tokens': 'thinking_tokens',
                'total_tokens': 'total_tokens',
            }.items() if type(counts.get(source)) is int and counts[source] >= 0}
            if recorded_reads:
                tool_events.append({
                    'name': 'antigravity_read_file',
                    'settled': True,
                    'paired': True,
                    'status': 'completed',
                    'exit_code': 0,
                    'candidate_reads': [{'path': p, 'sha256': d} for p, d in sorted(recorded_reads.items())],
                })
            evidence.update(
                turn=str(uuid5(NAMESPACE_URL, f'antigravity:{session}:1')),
                usage=usage or None,
                usage_source='antigravity' if usage else None,
                tools=tool_events,
            )
            return reply
