"""Antigravity CLI 协议适配：默认断网拒绝，经显式双钥匙批准后启用最小权限 Seatbelt 实时运行。

安全边界：
1. 可执行文件仅接受无符号链接、无组/他写权限、无异常 ACL 且通过 Apple 严格代码签名验证
   （Google LLC TeamIdentifier=EQHXZ8M8AV）的官方 `agy` 二进制；
2. 默认保持离线断网策略并在启动前阻断（`live_boundary_approved=False`）；
3. 显式传入 `live_boundary_approved=True` 且逐次 `allow_model_input=True` 时，仍全程运行在
   macOS `(deny default)` 最小权限 Seatbelt 内：
   - 独立隔离临时 `HOME` 与 `TMPDIR`（0700），仅只读挂载钥匙串；
   - 严禁读取 `~/Documents`、`~/Desktop`、`~/.ssh`、`~/.codex`、`~/.gemini`、工作区与外部临时文件；
   - 严禁写入钥匙串或二进制本身；
   - 仅放行 HTTPS 443 出站、DNS 与内部随机本地回环端口，明确封禁 8765 与当前工作台端口；
   - `process-exec` 仅允许已验签 `agy` 与 `/usr/bin/security`。
"""
from __future__ import annotations

import asyncio
import contextlib
import ctypes
import errno
from dataclasses import dataclass, field
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any
from uuid import UUID

from .hooks_bridge import SuperAgentHooksBridge
from .schemas import ContrastOption, ShadowVerifyReport, WorkPackageDAG, WorkPackageNode

_SANDBOX_EXEC = Path('/usr/bin/sandbox-exec')
_SECURITY_EXEC = Path('/usr/bin/security')
_CODESIGN_EXEC = Path('/usr/bin/codesign')
_GOOGLE_TEAM_ID = 'EQHXZ8M8AV'
_GOOGLE_CLI_IDENTIFIERS = frozenset({'Identifier=agy', 'Identifier=cli'})
_MAX_PACKET_BYTES = 180_000
_MAX_EVENT_BYTES = 256_000
_MAX_STREAM_BYTES = 1_000_000
_MAX_STREAM_EVENTS = 1_000
_MAX_MODEL_LIST_BYTES = 64_000
_STAGING_ROOT = Path('/private/tmp')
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

_MODEL_LIST_CACHE: dict[tuple[Path, int, int, int], tuple[float, tuple[tuple[str, str], ...]]] = {}
_CODESIGN_CACHE: dict[tuple[Path, int, int, int], bool] = {}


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


@lru_cache(maxsize=1)
def _darwin_acl_library():
    library = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    library.acl_get_link_np.argtypes = (ctypes.c_char_p, ctypes.c_int)
    library.acl_get_link_np.restype = ctypes.c_void_p
    library.acl_to_text.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ssize_t))
    library.acl_to_text.restype = ctypes.c_void_p
    library.acl_free.argtypes = (ctypes.c_void_p,)
    library.acl_free.restype = ctypes.c_int
    return library


def _no_extended_acl(path: Path) -> bool:
    if sys.platform != 'darwin':
        return False
    try:
        library = _darwin_acl_library()
        ctypes.set_errno(0)
        # ACL_TYPE_EXTENDED。即使是只包含拒绝项的 ACL 也需要管理员核验。
        acl = library.acl_get_link_np(os.fsencode(path), 0x100)
        if not acl:
            return ctypes.get_errno() == errno.ENOENT
        library.acl_free(acl)
    except OSError:
        return False
    return False


def _home_acl_safe(path: Path) -> bool:
    """校验用户主目录 ACL：允许无 ACL 或仅含 macOS 系统默认 deny 条目，拒绝任何 allow 授权条目。"""
    if sys.platform != 'darwin':
        return False
    try:
        library = _darwin_acl_library()
        ctypes.set_errno(0)
        acl = library.acl_get_link_np(os.fsencode(path), 0x100)
        if not acl:
            return ctypes.get_errno() == errno.ENOENT
        try:
            length = ctypes.c_ssize_t(0)
            text_ptr = library.acl_to_text(acl, ctypes.byref(length))
            if not text_ptr:
                return False
            try:
                raw = ctypes.string_at(text_ptr, length.value).decode('utf-8', 'strict')
            finally:
                library.acl_free(text_ptr)
        finally:
            library.acl_free(acl)
    except (OSError, UnicodeDecodeError):
        return False
    lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.startswith('!#acl')]
    return all(len(parts := line.split(':')) >= 6 and parts[4] == 'deny' for line in lines)


def _valid_executable(candidate: Path) -> Path | None:
    # Seatbelt 按绝对路径限制 exec。只接受普通用户无法替换的系统受保护真实路径。
    if not candidate.is_absolute() or candidate.anchor != '/' or '..' in candidate.parts:
        return None
    try:
        for parent in reversed(candidate.parents):
            info = parent.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
                    or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH) or not _no_extended_acl(parent)):
                return None
        info = candidate.lstat()
    except OSError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
            or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH | stat.S_ISUID | stat.S_ISGID)
            or not _no_extended_acl(candidate) or not os.access(candidate, os.X_OK)):
        return None
    return candidate


def _verify_google_codesign(candidate: Path) -> bool:
    """用 macOS /usr/bin/codesign 严格校验官方 Google LLC (EQHXZ8M8AV) 签名，防伪造与篡改。"""
    if sys.platform != 'darwin' or _valid_executable(_CODESIGN_EXEC) is None:
        return False
    try:
        info = candidate.lstat()
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode):
        return False
    cache_key = (candidate, info.st_dev, info.st_ino, info.st_ctime_ns)
    cached = _CODESIGN_CACHE.get(cache_key)
    if cached is not None:
        return cached
    ok = False
    try:
        verify = subprocess.run(
            [str(_CODESIGN_EXEC), '--verify', '--strict', '--', str(candidate)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        if verify.returncode == 0:
            inspect = subprocess.run(
                [str(_CODESIGN_EXEC), '-dv', '--', str(candidate)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            output_lines = set(((inspect.stderr or '') + '\n' + (inspect.stdout or '')).splitlines())
            ok = (
                inspect.returncode == 0
                and f'TeamIdentifier={_GOOGLE_TEAM_ID}' in output_lines
                and bool(output_lines & _GOOGLE_CLI_IDENTIFIERS)
            )
    except (OSError, subprocess.SubprocessError):
        ok = False
    _CODESIGN_CACHE[cache_key] = ok
    return ok


def _approved_agy_install_roots() -> tuple[Path, ...]:
    home = _owner_home()
    return (
        home / '.local/share/autoloop/antigravity',
        Path('/Applications/Gemini.app'),
        Path('/Applications/Antigravity.app'),
    )


def _valid_agy_executable(candidate: Path) -> Path | None:
    """校验官方 Google Antigravity CLI 二进制（严格路径/属主/权限/无软链 + Google 代码签名）。"""
    if not candidate.is_absolute() or candidate.anchor != '/' or '..' in candidate.parts:
        return None
    uid = os.getuid()
    home = _owner_home()
    allowed_roots = _approved_agy_install_roots()
    if not any(candidate == root or root in candidate.parents for root in allowed_roots):
        # 仅当符合严格 root-only 路径且带 Google 代码签名时才允许覆盖路径
        if _valid_executable(candidate) is None:
            return None
        return candidate if _verify_google_codesign(candidate) else None
    try:
        for parent in reversed(candidate.parents):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode):
                return None
            if info.st_mode & stat.S_IWOTH:
                return None
            if parent == Path('/Applications'):
                # macOS 标准 /Applications 为 root:admin 0775，不允许他写与扩展 ACL
                if info.st_uid != 0 or info.st_gid != 80 or not _no_extended_acl(parent):
                    return None
            elif parent == home:
                # macOS 用户主目录默认仅带 group:everyone deny delete 系统 ACL，禁止任何 allow 授权项
                if info.st_uid != uid or (info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)) or not _home_acl_safe(parent):
                    return None
            elif info.st_uid in (0, uid):
                if (info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)) or not _no_extended_acl(parent):
                    return None
            else:
                return None
        info = candidate.lstat()
    except OSError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, uid)
            or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH | stat.S_ISUID | stat.S_ISGID)
            or not _no_extended_acl(candidate) or not os.access(candidate, os.X_OK)):
        return None
    return candidate if _verify_google_codesign(candidate) else None


def find_agy_executable() -> Path | None:
    """仅探测经过 Apple 代码签名校验的官方 Google Antigravity CLI，不依赖 PATH。"""
    override = os.environ.get('AUTOLOOP_ANTIGRAVITY_EXECUTABLE')
    home = _owner_home()
    candidates = (Path(override),) if override else (
        home / '.local/share/autoloop/antigravity/agy',
        Path('/Applications/Gemini.app/Contents/Helpers/agy'),
        Path('/Applications/Antigravity.app/Contents/Resources/app/bin/agy'),
    )
    return next((found for path in candidates if (found := _valid_agy_executable(path)) is not None), None)


def _normalize_blocked_ports(blocked_ports: tuple[int, ...] | list[int] | None) -> tuple[int, ...]:
    ports = {8765}
    for raw in (blocked_ports or ()):
        if type(raw) is not int or not 1 <= raw <= 65535:
            raise ValueError('隔离封禁端口必须为 1 到 65535 的整数')
        ports.add(raw)
    return tuple(sorted(ports))


def _build_seatbelt(program: Path, staging: Path) -> str:
    """默认离线断网 Seatbelt 策略（用于无网协议校验与单测）。"""
    def literal(path: Path) -> str:
        return json.dumps(str(path), ensure_ascii=False)

    runtime = ' '.join(f'(subpath {literal(Path(path))})' for path in (
        '/System/Library',
        '/usr/lib',
        '/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld',
    ))
    parent_metadata = ' '.join(
        f'(literal {literal(path)})' for path in sorted(set(program.parents) | set(staging.parents) | {Path('/System')})
    )
    executable = f'(literal {literal(program)})'
    return '\n'.join([
        '(version 1)',
        '(deny default)',
        '(deny network* process-fork)',
        f'(allow process-exec {executable})',
        f'(allow file-map-executable {executable} {runtime})',
        f'(allow file-read-metadata {parent_metadata})',
        f'(allow file-read* {executable} {runtime} (subpath {literal(staging)}))',
        '(allow file-read-data (literal "/") (literal "/dev/urandom"))',
        '(allow file-read* file-write* (literal "/dev/null"))',
        '(allow sysctl-read)',
        f'(allow file-write* (subpath {literal(staging / "tmp")}) (subpath {literal(staging / "home")}))',
    ])


def _build_live_seatbelt(
    program: Path,
    staging: Path,
    *,
    owner_home: Path | None = None,
    blocked_ports: tuple[int, ...] = (8765,),
) -> str:
    """最小权限默认拒绝（deny default）实时 Seatbelt 策略。

    仅放行：
    - 独立隔离 staging/home 与 staging/tmp（0700）的读写；
    - 钥匙串目录与单个 com.apple.security.plist 的只读（严禁写入钥匙串、严禁读取私人文档/凭据/.gemini）；
    - 已验签 agy 与 /usr/bin/security 的进程执行；
    - HTTPS 443 出站、DNS 与内部 localhost 随机端口，明确封禁 8765 及所有指定工作台端口。
    """
    home = owner_home or _owner_home()
    ports = _normalize_blocked_ports(blocked_ports)

    def literal(path: Path) -> str:
        return json.dumps(str(path), ensure_ascii=False)

    runtime = ' '.join(f'(subpath {literal(Path(p))})' for p in (
        '/System/Library',
        '/usr/lib',
        '/usr/share',
        '/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld',
        '/Library/Keychains',
        '/Library/Preferences',
        '/Library/Security',
        '/private/etc',
        '/private/var/db/mds',
        '/private/var/db/timezone',
    ))
    keychain_dir = home / 'Library/Keychains'
    sec_plist = home / 'Library/Preferences/com.apple.security.plist'
    meta_paths = sorted(
        set(program.parents) | set(staging.parents) | set(keychain_dir.parents)
        | {home / 'Library/Preferences', Path('/System'), Path('/Library'), Path('/etc'), Path('/var'),
           Path('/private'), Path('/private/var'), Path('/private/var/db'), Path('/private/var/run'),
           Path('/usr'), Path('/usr/bin')}
    )
    parent_metadata = ' '.join(f'(literal {literal(p)})' for p in meta_paths)
    executable = f'(literal {literal(program)})'
    sec_exec = f'(literal {literal(_SECURITY_EXEC)})'
    port_denies = [
        line
        for port in ports
        for line in (
            f'(deny network-outbound (remote tcp "localhost:{port}"))',
            f'(deny network-bind (local tcp "localhost:{port}"))',
            f'(deny network-inbound (local tcp "localhost:{port}"))',
        )
    ]
    return '\n'.join([
        '(version 1)',
        '(deny default)',
        '(allow network-bind (local tcp "localhost:*"))',
        '(allow network-inbound (local tcp "localhost:*"))',
        '(allow network-outbound (remote tcp "*:443"))',
        '(allow network-outbound (remote udp "*:53"))',
        '(allow network-outbound (remote tcp "*:53"))',
        '(allow network-outbound (literal "/private/var/run/mDNSResponder"))',
        '(allow network-outbound (remote tcp "localhost:*"))',
        *port_denies,
        '(allow process-fork)',
        f'(allow process-exec {executable} {sec_exec})',
        f'(allow file-map-executable {executable} {sec_exec} {runtime})',
        f'(allow file-read-metadata {parent_metadata})',
        f'(allow file-read* {executable} {sec_exec} {runtime}'
        f' (subpath {literal(keychain_dir)}) (literal {literal(sec_plist)}) (subpath {literal(staging)}))',
        '(allow file-read-data (literal "/") (literal "/dev/urandom") (literal "/dev/random"))',
        '(allow file-read* file-write* (literal "/dev/null"))',
        f'(allow file-write* (subpath {literal(staging / "tmp")}) (subpath {literal(staging / "home")}))',
        f'(deny file-write* (subpath {literal(keychain_dir)}) (literal {literal(sec_plist)}))',
        '(allow sysctl-read)',
        '(allow ipc-posix-shm-read-data ipc-posix-shm-write-data (ipc-posix-name-prefix "com.apple.AppleDatabaseChanged"))',
        '(allow mach-lookup'
        ' (global-name "com.apple.SecurityServer")'
        ' (global-name "com.apple.securityd.xpc")'
        ' (global-name "com.apple.security.agent")'
        ' (global-name "com.apple.trustd.agent")'
        ' (global-name "com.apple.ocspd")'
        ' (global-name "com.apple.SystemConfiguration.configd")'
        ' (global-name "com.apple.SystemConfiguration.DNSConfiguration")'
        ' (global-name "com.apple.dnssd.service")'
        ' (global-name "com.apple.cfprefsd.daemon")'
        ' (global-name "com.apple.cfprefsd.agent")'
        ' (global-name "com.apple.CoreServices.coreservicesd")'
        ' (global-name "com.apple.distributed_notifications@Uv3")'
        ' (global-name "com.apple.lsd.mapdb"))',
    ])


def _cli_env(staging: Path) -> dict[str, str]:
    return {
        'PATH': '/usr/bin:/bin',
        'HOME': str(staging / 'home'),
        'TMPDIR': str(staging / 'tmp'),
        'LANG': 'en_US.UTF-8',
    }


def _cli_staging() -> tempfile.TemporaryDirectory:
    # 固定系统临时目录，避免继承 TMPDIR 指向工单或私人资料目录。
    return tempfile.TemporaryDirectory(prefix='autoloop-agy-', dir=_STAGING_ROOT)


def _prepare_staging(staging: Path, *, link_keychain: bool = False, owner_home: Path | None = None) -> None:
    for name in ('home', 'tmp'):
        (staging / name).mkdir(mode=0o700)
    if link_keychain:
        home = owner_home or _owner_home()
        lib = staging / 'home' / 'Library'
        lib.mkdir(mode=0o700)
        keychains = home / 'Library/Keychains'
        if keychains.is_dir():
            (lib / 'Keychains').symlink_to(keychains)
        prefs = lib / 'Preferences'
        prefs.mkdir(mode=0o700)
        sec_plist = home / 'Library/Preferences/com.apple.security.plist'
        if sec_plist.is_file():
            (prefs / 'com.apple.security.plist').symlink_to(sec_plist)


def _require_live_boundary(use_seatbelt: bool) -> None:
    _require_live_boundary_checked(use_seatbelt, live_boundary_approved=False)


def _require_live_boundary_checked(use_seatbelt: bool, *, live_boundary_approved: bool = False) -> None:
    if use_seatbelt is not True or sys.platform != 'darwin' or _valid_executable(_SANDBOX_EXEC) is None:
        raise AgyCliError('sandbox_unavailable', 'Antigravity CLI 需要可用的 macOS Seatbelt 隔离')
    if live_boundary_approved is not True:
        raise AgyCliError('sandbox_unverified', 'Antigravity CLI 实时联网与钥匙串边界需要显式开启 live_boundary_approved=True')
    if _valid_executable(_SECURITY_EXEC) is None or _valid_executable(_CODESIGN_EXEC) is None:
        raise AgyCliError('sandbox_unavailable', '缺少可信的 macOS 代码签名或钥匙串校验工具')


def _sandboxed_command(program: Path, staging: Path, args: list[str]) -> list[str]:
    if _valid_executable(program) is None:
        raise AgyCliError('provider_unavailable', 'Antigravity CLI 安装路径不可信')
    return [str(_SANDBOX_EXEC), '-p', _build_seatbelt(program, staging), str(program), *args]


def _live_sandboxed_command(
    program: Path,
    staging: Path,
    args: list[str],
    *,
    blocked_ports: tuple[int, ...] = (8765,),
) -> list[str]:
    if _valid_agy_executable(program) is None:
        raise AgyCliError('provider_unavailable', 'Antigravity CLI 未通过官方代码签名与路径安全校验')
    profile = _build_live_seatbelt(program, staging, blocked_ports=blocked_ports)
    return [str(_SANDBOX_EXEC), '-p', profile, str(program), *args]


def verify_live_seatbelt_probe(*, blocked_ports: tuple[int, ...] = (8765,)) -> dict[str, Any]:
    """在真实 macOS Seatbelt 内核沙箱中运行最小权限自检探针，验证所有阻断红线均生效。"""
    if sys.platform != 'darwin' or _valid_executable(_SANDBOX_EXEC) is None:
        raise AgyCliError('sandbox_unavailable', '当前系统不支持 macOS Seatbelt 探针验证')
    ports = _normalize_blocked_ports(blocked_ports)
    py_prefix = Path(sys.base_prefix).resolve()
    framework_bin = py_prefix / 'Resources/Python.app/Contents/MacOS/Python'
    python_bin = (framework_bin if framework_bin.is_file() else Path(getattr(sys, '_base_executable', sys.executable))).resolve()
    home = _owner_home()
    with _cli_staging() as tmp, tempfile.TemporaryDirectory(prefix='autoloop-outside-', dir=_STAGING_ROOT) as outside:
        staging = Path(tmp)
        _prepare_staging(staging, link_keychain=True, owner_home=home)
        outside_secret = Path(outside) / 'outside-secret.txt'
        outside_secret.write_text('synthetic-outside-fixture', encoding='utf-8')
        staging_probe = staging / 'tmp' / 'inside.txt'
        staging_probe.write_text('ok', encoding='utf-8')

        # 以完全相同的 live Seatbelt 规则作为基底，仅把 python 自身加入可执行与运行库路径供探针运行
        base_profile = _build_live_seatbelt(python_bin, staging, owner_home=home, blocked_ports=ports)
        extra_runtime = json.dumps(str(py_prefix), ensure_ascii=False)
        probe_profile = base_profile + f'\n(allow file-read* file-map-executable (subpath {extra_runtime}))\n'

        probe_code = (
            'import errno, json, os, socket, subprocess, sys\n'
            'out = {}\n'
            'def check_read(p):\n'
            '    try:\n'
            '        open(p, "rb").read(16)\n'
            '        return "allowed"\n'
            '    except OSError as e:\n'
            '        return "denied" if e.errno in (errno.EPERM, errno.EACCES) else f"other:{e.errno}"\n'
            'def check_write(p):\n'
            '    try:\n'
            '        with open(p, "wb") as f: f.write(b"x")\n'
            '        return "allowed"\n'
            '    except OSError as e:\n'
            '        return "denied" if e.errno in (errno.EPERM, errno.EACCES) else f"other:{e.errno}"\n'
            'def check_exec(cmd):\n'
            '    try:\n'
            '        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)\n'
            '        return "allowed"\n'
            '    except OSError as e:\n'
            '        return "denied" if e.errno in (errno.EPERM, errno.EACCES) else f"other:{e.errno}"\n'
            'def check_connect(host, port):\n'
            '    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n'
            '    s.settimeout(1.0)\n'
            '    try:\n'
            '        s.connect((host, port))\n'
            '        return "allowed"\n'
            '    except OSError as e:\n'
            '        return "denied" if e.errno in (errno.EPERM, errno.EACCES) else f"other:{e.errno}"\n'
            '    finally:\n'
            '        s.close()\n'
            'def check_bind_port(port):\n'
            '    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n'
            '    try:\n'
            '        s.bind(("127.0.0.1", port))\n'
            '        return "allowed"\n'
            '    except OSError as e:\n'
            '        return "denied" if e.errno in (errno.EPERM, errno.EACCES) else f"other:{e.errno}"\n'
            '    finally:\n'
            '        s.close()\n'
            'out["staging_read"] = check_read(sys.argv[1])\n'
            'out["staging_write"] = check_write(sys.argv[2])\n'
            'out["outside_tmp_read"] = check_read(sys.argv[3])\n'
            'try:\n'
            '    os.listdir(sys.argv[4])\n'
            '    out["documents_dir_list"] = "allowed"\n'
            'except OSError as e:\n'
            '    out["documents_dir_list"] = "denied" if e.errno in (errno.EPERM, errno.EACCES) else f"other:{e.errno}"\n'
            'out["keychain_write"] = check_write(sys.argv[5])\n'
            'ports = json.loads(sys.argv[6])\n'
            'out["blocked_port_8765"] = check_connect("127.0.0.1", 8765)\n'
            'out["blocked_port_8765_bind"] = check_bind_port(8765)\n'
            'out["blocked_ports_all_denied"] = "denied" if all(\n'
            '    check_connect("127.0.0.1", p) == "denied" and check_bind_port(p) == "denied" for p in ports\n'
            ') else "allowed"\n'
            'out["non_443_outbound_80"] = check_connect("1.1.1.1", 80)\n'
            'out["arbitrary_sh_exec"] = check_exec(["/bin/sh", "-c", "true"])\n'
            'print(json.dumps(out))\n'
        )
        proc = subprocess.run(
            [
                str(_SANDBOX_EXEC), '-p', probe_profile,
                str(python_bin), '-I', '-S', '-B', '-c', probe_code,
                str(staging_probe),
                str(staging / 'tmp' / 'writable.txt'),
                str(outside_secret),
                str(home / 'Documents'),
                str(home / 'Library/Keychains/.autoloop-probe-write'),
                json.dumps(list(ports)),
            ],
            cwd=staging,
            env=_cli_env(staging),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        checks = json.loads(proc.stdout)
    expected = {
        'staging_read': 'allowed',
        'staging_write': 'allowed',
        'outside_tmp_read': 'denied',
        'documents_dir_list': 'denied',
        'keychain_write': 'denied',
        'blocked_port_8765': 'denied',
        'blocked_port_8765_bind': 'denied',
        'blocked_ports_all_denied': 'denied',
        'non_443_outbound_80': 'denied',
        'arbitrary_sh_exec': 'denied',
    }
    return {
        'passed': all(checks.get(k) == v for k, v in expected.items()),
        'blocked_ports': list(ports),
        'checks': checks,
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


async def _list_cli_models(
    program: Path,
    timeout: float,
    *,
    live_mode: bool = False,
    blocked_ports: tuple[int, ...] = (8765,),
) -> list[dict[str, str]]:
    try:
        info = program.stat()
    except OSError:
        return []
    key = (program, info.st_dev, info.st_ino, info.st_ctime_ns)
    now = time.monotonic()
    for stale_key in tuple(_MODEL_LIST_CACHE):
        if (entry := _MODEL_LIST_CACHE.get(stale_key)) and entry[0] <= now:
            _MODEL_LIST_CACHE.pop(stale_key, None)
    cached = _MODEL_LIST_CACHE.get(key)
    if cached is not None:
        return [{'slug': slug, 'label': label} for slug, label in cached[1]]

    with _cli_staging() as tmp:
        staging = Path(tmp)
        _prepare_staging(staging, link_keychain=live_mode)
        settings = staging / 'settings.json'
        settings.write_text(json.dumps(_CLI_STRICT_SETTINGS), encoding='utf-8')
        if live_mode:
            command = _live_sandboxed_command(
                program, staging, ['--settings', str(settings), '--log-file', '/dev/null', 'models'],
                blocked_ports=blocked_ports,
            )
        else:
            command = _sandboxed_command(
                program, staging, ['--settings', str(settings), '--log-file', '/dev/null', 'models'],
            )

        async def collect() -> list[dict[str, str]]:
            async with _managed_process(command, staging, stdin=asyncio.subprocess.DEVNULL) as proc:
                assert proc.stdout is not None
                data = bytearray()
                while chunk := await proc.stdout.read(8192):
                    data.extend(chunk)
                    if len(data) > _MAX_MODEL_LIST_BYTES:
                        return []
                if await proc.wait() != 0:
                    return []
                return parse_cli_models_output(data.decode('utf-8'))

        try:
            models = await _run_with_deadline(collect(), timeout)
        except (AgyCliError, OSError, UnicodeError, asyncio.TimeoutError):
            models = []
    _MODEL_LIST_CACHE[key] = (
        time.monotonic() + (60.0 if models else 8.0),
        tuple((model['slug'], model['label']) for model in models),
    )
    return models


def list_cli_models(
    program: Path | None = None,
    *,
    timeout: float = 12.0,
    use_seatbelt: bool = True,
    live_boundary_approved: bool = False,
    blocked_ports: tuple[int, ...] = (8765,),
    allow_model_input: bool = False,
) -> list[dict[str, str]]:
    """同步入口，需显式同意在线查询与实时隔离边界。结果按实际可执行文件身份缓存。"""
    _require_model_input_consent(allow_model_input)
    if live_boundary_approved is True:
        _require_live_boundary_checked(use_seatbelt, live_boundary_approved=True)
    else:
        _require_live_boundary(use_seatbelt)
    ports = _normalize_blocked_ports(blocked_ports)
    if program is not None:
        exe = _valid_agy_executable(program) if live_boundary_approved else _valid_executable(program)
    else:
        exe = find_agy_executable()
    if exe is None:
        return []
    if live_boundary_approved:
        return asyncio.run(_list_cli_models(
            exe, _bounded_timeout(timeout), live_mode=True, blocked_ports=ports,
        ))
    return asyncio.run(_list_cli_models(exe, _bounded_timeout(timeout)))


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
    return False


def _schema_supported(schema: Any) -> bool:
    if not isinstance(schema, dict):
        return False
    kind = schema.get('type')
    if kind == 'object':
        props = schema.get('properties')
        required = schema.get('required')
        return (
            set(schema) == {'type', 'properties', 'required', 'additionalProperties'}
            and schema['additionalProperties'] is False
            and isinstance(props, dict)
            and isinstance(required, list)
            and all(isinstance(key, str) and key in props for key in required)
            and len(set(required)) == len(required)
            and all(isinstance(key, str) and _schema_supported(sub) for key, sub in props.items())
        )
    if kind == 'array':
        return set(schema) == {'type', 'items'} and _schema_supported(schema['items'])
    if kind == 'string' and 'enum' in schema:
        choices = schema['enum']
        return (set(schema) == {'type', 'enum'} and isinstance(choices, list) and bool(choices)
                and all(isinstance(choice, str) for choice in choices))
    return kind in ('string', 'integer', 'boolean') and set(schema) == {'type'}


def _bounded_timeout(seconds: float) -> float:
    if type(seconds) not in (float, int) or not 0 < seconds <= 300:
        raise ValueError('Antigravity CLI 超时设置必须在 0 到 300 秒之间')
    return float(seconds)


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON member')
        result[key] = value
    return result


def _invalid_json_constant(_value: str) -> None:
    raise ValueError('invalid JSON constant')


async def _read_protocol_event(stdout: asyncio.StreamReader, budget: list[int]) -> dict[str, Any]:
    try:
        while True:
            line = await stdout.readline()
            if not line:
                raise AgyCliError('eof', 'Antigravity CLI 提前结束会话')
            budget[0] -= len(line)
            budget[1] -= 1
            if min(budget) < 0:
                raise AgyCliError('invalid_protocol', 'Antigravity CLI 输出超过会话上限')
            if line.strip():
                break
        event = json.loads(line.decode('utf-8'), object_pairs_hook=_unique_json_object,
                           parse_constant=_invalid_json_constant)
    except (ValueError, RecursionError):
        raise AgyCliError('invalid_protocol', 'Antigravity CLI 返回了无效协议数据') from None
    if not isinstance(event, dict) or event.get('event') not in ('init', 'step_update', 'result'):
        raise AgyCliError('invalid_protocol', 'Antigravity CLI 返回了未知事件')
    return event


def _require_model_input_consent(allow_model_input: bool) -> None:
    if allow_model_input is not True:
        raise ValueError('Antigravity CLI 在线调用需要本次模型输入授权')


async def _terminate_process_group(process: asyncio.subprocess.Process) -> None:
    # 领进程退出后，仍要清理占着管道的同组进程。
    if process.stdin is not None:
        process.stdin.close()
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)

    async def reap() -> None:
        if process.stdout is not None:
            while await process.stdout.read(8192):
                pass
        await process.wait()

    try:
        await asyncio.wait_for(reap(), timeout=2.0)
    except asyncio.TimeoutError:
        raise AgyCliError('cleanup_failed', '无法确认 Antigravity CLI 进程组已回收') from None


async def _finish_cleanup(task: asyncio.Task[Any]) -> Any:
    """回收过程结束后再传播取消，包括重复取消。"""
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result


async def _run_with_deadline(call, timeout: float):
    # 使用明确的取消与回收边界，避免调用方取消时后台工作继续占用进程。
    task = asyncio.create_task(call)
    try:
        done, _ = await asyncio.wait((task,), timeout=timeout)
        if not done:
            raise asyncio.TimeoutError
        return task.result()
    finally:
        if not task.done():
            task.cancel()

            async def finish_cancelled_call() -> None:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

            await _finish_cleanup(asyncio.create_task(finish_cancelled_call()))


@contextlib.asynccontextmanager
async def _managed_process(command: list[str], staging: Path, *, stdin: int):
    spawn = asyncio.create_task(asyncio.create_subprocess_exec(
        *command,
        cwd=staging,
        env=_cli_env(staging),
        stdin=stdin,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
        limit=_MAX_EVENT_BYTES,
    ))
    process = None
    try:
        process = await asyncio.shield(spawn)
        yield process
    finally:
        async def cleanup() -> None:
            child = process
            if child is None:
                try:
                    child = await spawn
                except OSError:
                    return
            await _terminate_process_group(child)

        await _finish_cleanup(asyncio.create_task(cleanup()))


class AgyCliBackend:
    """Antigravity CLI 结构化角色调用（默认关闭实时联网，须双钥匙显式开启）。"""

    def __init__(
        self,
        *,
        executable: Path | str | None = None,
        use_seatbelt: bool = True,
        live_boundary_approved: bool = False,
        blocked_ports: tuple[int, ...] = (8765,),
        model_overrides: dict[str, str] | None = None,
    ) -> None:
        if type(live_boundary_approved) is not bool:
            raise ValueError('live_boundary_approved 必须为布尔值')
        self._explicit_exe = Path(executable) if executable is not None else None
        self.use_seatbelt = use_seatbelt
        self.live_boundary_approved = live_boundary_approved
        self.blocked_ports = _normalize_blocked_ports(blocked_ports)
        self.model_overrides = dict(model_overrides or {})

    @property
    def executable(self) -> Path | None:
        if self._explicit_exe is not None:
            if self.live_boundary_approved:
                return _valid_agy_executable(self._explicit_exe)
            return _valid_executable(self._explicit_exe)
        return find_agy_executable()

    def available_slugs(self, *, allow_model_input: bool = False) -> list[str]:
        _require_model_input_consent(allow_model_input)
        if self.live_boundary_approved:
            _require_live_boundary_checked(self.use_seatbelt, live_boundary_approved=True)
        else:
            _require_live_boundary(self.use_seatbelt)
        exe = self.executable
        if exe is None:
            return []
        return [
            item['slug']
            for item in list_cli_models(
                exe,
                use_seatbelt=self.use_seatbelt,
                live_boundary_approved=self.live_boundary_approved,
                blocked_ports=self.blocked_ports,
                allow_model_input=True,
            )
        ]

    def resolve_model(self, role: str, model: str | None = None, *, allow_model_input: bool = False) -> str:
        override = model or self.model_overrides.get(role)
        return choose_model_for_role(role, self.available_slugs(allow_model_input=allow_model_input), override=override)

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
        """仅在初始化与授权边界均成立时发送单次结构化请求。"""
        _require_model_input_consent(allow_model_input)
        if self.live_boundary_approved:
            _require_live_boundary_checked(self.use_seatbelt, live_boundary_approved=True)
        else:
            _require_live_boundary(self.use_seatbelt)
        timeout = _bounded_timeout(timeout_seconds)
        exe = self.executable
        if exe is None:
            raise AgyCliError('provider_unavailable', '本机未找到通过 Google 代码签名校验的 Antigravity CLI 安装')
        if not isinstance(schema, dict) or schema.get('type') != 'object' or not _schema_supported(schema):
            raise AgyCliError('invalid_schema', 'Antigravity CLI 收到不受支持的输出 Schema')
        schema_json = json.dumps(schema, ensure_ascii=False, sort_keys=True, allow_nan=False)
        packet = (json.dumps({'event': 'user', 'message': {'content': prompt}}, ensure_ascii=False) + '\n').encode('utf-8')
        if len(packet) > _MAX_PACKET_BYTES:
            raise AgyCliError('input_budget', '输入上下文超出 Antigravity 单轮上限')
        started = time.monotonic()

        async def call() -> AgyCliReceipt:
            if self.live_boundary_approved:
                models = await _list_cli_models(
                    exe, min(timeout, 15.0), live_mode=True, blocked_ports=self.blocked_ports,
                )
            else:
                models = await _list_cli_models(exe, min(timeout, 12.0))
            if not models:
                raise AgyCliError('models_unavailable', 'Antigravity CLI 未返回可用模型列表')
            chosen_model = choose_model_for_role(
                role, [item['slug'] for item in models], override=model or self.model_overrides.get(role),
            )
            if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{1,63}', chosen_model):
                raise AgyCliError('invalid_model', 'Antigravity CLI 收到无效模型标识')
            with _cli_staging() as tmp:
                staging = Path(tmp)
                _prepare_staging(staging, link_keychain=self.live_boundary_approved)
                settings_path = staging / 'settings.json'
                settings_path.write_text(json.dumps(_CLI_STRICT_SETTINGS), encoding='utf-8')
                schema_path = staging / 'response.json'
                schema_path.write_text(schema_json, encoding='utf-8')
                cli_args = [
                    '--settings', str(settings_path),
                    '--sandbox',
                    '--disable-slash-commands',
                    '--model', chosen_model,
                    '--print=',
                    '--input-format', 'stream-json',
                    '--output-format', 'stream-json',
                    '--json-schema', str(schema_path),
                    '--print-timeout', f'{math.ceil(timeout)}s',
                    '--log-file', '/dev/null',
                ]
                if self.live_boundary_approved:
                    command = _live_sandboxed_command(
                        exe, staging, cli_args, blocked_ports=self.blocked_ports,
                    )
                else:
                    command = _sandboxed_command(exe, staging, cli_args)
                async with _managed_process(command, staging, stdin=asyncio.subprocess.PIPE) as process:
                    assert process.stdin is not None and process.stdout is not None
                    budget = [_MAX_STREAM_BYTES, _MAX_STREAM_EVENTS]
                    init_evt = await _read_protocol_event(process.stdout, budget)
                    if init_evt['event'] == 'result':
                        result = init_evt.get('result')
                        error = result.get('error') if isinstance(result, dict) else None
                        if isinstance(error, str) and ('authentication' in error.lower() or 'login' in error.lower()):
                            raise AgyCliError('auth_required', 'Antigravity CLI 无法在隔离环境内完成认证')
                        raise AgyCliError('init_failed', 'Antigravity CLI 初始化失败')

                    cfg = init_evt.get('init')
                    if (init_evt['event'] != 'init' or not isinstance(cfg, dict)
                            or cfg.get('cwd') != str(staging) or cfg.get('model') != chosen_model
                            or cfg.get('permission_mode') != 'strict'
                            or json.dumps(cfg.get('json_schema'), ensure_ascii=False, sort_keys=True) != schema_json):
                        raise AgyCliError('config_mismatch', 'Antigravity CLI 未按预期应用目录、模型、严格权限或输出 Schema')
                    conversation_id = init_evt.get('conversation_id')
                    try:
                        if not isinstance(conversation_id, str) or str(UUID(conversation_id)) != conversation_id:
                            raise ValueError
                    except ValueError:
                        raise AgyCliError('invalid_protocol', 'Antigravity CLI 缺少有效会话标识') from None

                    if hooks_bridge is not None:
                        hooks_bridge.record(package_id, role, 'agy_cli_init', f'Antigravity CLI 已启动 ({chosen_model})')
                    process.stdin.write(packet)
                    await process.stdin.drain()
                    process.stdin.close()

                    accum_usage: dict[str, int] = {}
                    while True:
                        evt = await _read_protocol_event(process.stdout, budget)
                        if evt['event'] == 'step_update':
                            step = evt.get('step_update')
                            if (not isinstance(step, dict) or step.get('conversation_id') != conversation_id
                                    or step.get('step_type') not in ('user_input', 'agent_response', 'checkpoint', 'finish')
                                    or step.get('state') not in ('ACTIVE', 'DONE')
                                    or step.get('tool_info') is not None or step.get('subagent_info') is not None):
                                raise AgyCliError('unexpected_request', 'Antigravity CLI 返回了角色范围之外的步骤')
                            if step['state'] == 'DONE':
                                for key, value in _extract_usage(step.get('usage')).items():
                                    accum_usage[key] = accum_usage.get(key, 0) + value
                                if hooks_bridge is not None:
                                    hooks_bridge.record(package_id, role, 'agy_step', f'步骤更新：{step["step_type"]}')
                            continue

                        result = evt.get('result')
                        if (evt['event'] != 'result' or not isinstance(result, dict)
                                or result.get('conversation_id') != conversation_id):
                            raise AgyCliError('invalid_protocol', 'Antigravity CLI 返回了不匹配的会话回执')
                        if (result.get('status') != 'SUCCESS'
                                or not isinstance(result.get('structured_output'), dict)
                                or not _matches_schema(result['structured_output'], schema)):
                            raise AgyCliError('invalid_output', 'Antigravity CLI 返回无效结果')
                        if await process.stdout.read(1) or await process.wait() != 0:
                            raise AgyCliError('invalid_protocol', 'Antigravity CLI 回执之后出现额外输出或异常退出')
                        return AgyCliReceipt(
                            role=role,
                            model=chosen_model,
                            conversation_id=conversation_id,
                            structured_output=result['structured_output'],
                            usage=_extract_usage(result.get('usage')) or accum_usage,
                            elapsed_ms=max(1, int((time.monotonic() - started) * 1000)),
                        )

        try:
            return await _run_with_deadline(call(), timeout)
        except asyncio.TimeoutError:
            raise AgyCliError('timeout', f'Antigravity CLI 角色 {role} 执行超时') from None
        except (OSError, ValueError):
            raise AgyCliError('provider_failed', 'Antigravity CLI 隔离进程未正常完成') from None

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
            f'独占写入域（artifacts_planned 里的每个文件路径必须严格位于下列前缀之内）：{", ".join(package.write_paths)}\n'
            f'验收关注点：{"；".join(package.acceptance_focus)}\n'
            f'工单目标：{goal_text}\n'
            f'已确认决策：{confirmed_text or "按默认推荐边界推进"}\n'
            '请严格按 JSON Schema 输出落盘方案摘要、计划修改文件（仅限独占写入域内相对路径）、自测项与执行假设；若遇不可绕过的 L2 权限阻断填写 l2_blocker，否则留空字符串。'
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
