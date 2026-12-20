"""多引擎免额外中转安全驱动：OpenAI Codex、Google Antigravity、Anthropic Claude Code、DeepSeek Harness 及自定义 CLI。

统一实现 HarnessDriver 协议（probe + invoke + 原生 resume_session_id 续聊）：
- CodexBridgeDriver：复用本机 Codex CLI（exec / exec resume），原生 -s read-only / workspace-write 沙箱，支持附图与 Schema；
- AgyBridgeDriver：复用本机 agy CLI（支持 --resume 续聊），校验 Apple Developer ID (EQHXZ8M8AV) 代码签名 + macOS S2 Seatbelt 沙箱；
- ClaudeBridgeDriver：复用本机 Claude Code CLI（-p --output-format json --strict-mcp-config，支持 -r 续聊），配合 macOS S2 Seatbelt 禁写沙箱与只读工具白名单；
- DshBridgeDriver：复用本机 DeepSeek Harness CLI（dsh --profile headless --json，原生 read-only / workspace-write 沙箱，支持 --session-id 续聊）；
- CustomCliBridgeDriver：通过 ~/.local/share/autoloop-bridge/harnesses.json 零代码接入任意未来 CLI 编程工具（自动套用 macOS S2 Seatbelt 与防递归硬锁）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

from . import RUNTIME_LABELS
from .readers import can_decode_dsh_zstd
from .config import (
    BRIDGE_DEPTH_ENV,
    BridgePaths,
    CustomHarnessSpec,
    SAFE_MODEL_SLUG_RE,
    check_not_recursive,
    current_bridge_depth,
    load_custom_harness_specs,
    owner_home,
    read_claude_default_model,
    read_codex_default_model,
    trusted_executable,
)


_SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")
_CODESIGN_EXEC = Path("/usr/bin/codesign")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")

_PREFERRED_AGY_MODELS = (
    "gemini-4-neon-high",
    "gemini-4-carbon-high",
    "gemini-4-carbon-medium",
    "gemini-4-neon-medium",
    "claude-sonnet-5-5-high",
    "claude-opus-5-5-medium",
)


class DriverInvocationError(RuntimeError):
    """带结构化错误码的驱动调用异常。"""

    def __init__(self, code: str, message: str, *, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class DriverStatus:
    runtime: str
    installed: bool
    available: bool
    executable: str | None
    signed_verified: bool | None
    auth_detected: bool | None
    model_discovery: str
    sandbox_strategy: str
    default_model: str | None
    models: list[str]
    hint: str
    label: str = ""
    capabilities: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "runtime": self.runtime,
            "label": self.label or RUNTIME_LABELS.get(self.runtime, self.runtime),
            "installed": self.installed,
            "available": self.available,
            "executable": self.executable,
            "signed_verified": self.signed_verified,
            "auth_detected": self.auth_detected,
            "model_discovery": self.model_discovery,
            "sandbox_strategy": self.sandbox_strategy,
            "default_model": self.default_model,
            "models": self.models,
            "capabilities": self.capabilities,
            "hint": self.hint,
        }


@dataclass(frozen=True)
class PeerRunResult:
    runtime: str
    model: str
    sandbox_mode: str
    session_id: str
    structured: dict[str, Any]
    raw_text: str
    evidence: list[dict[str, Any]]
    duration_ms: int
    resumed_from: str = ""


def _copy_proxy_env(env: dict[str, str]) -> None:
    for proxy_key in (
        "HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY",
        "https_proxy", "http_proxy", "all_proxy", "no_proxy",
    ):
        if proxy_key in os.environ:
            env[proxy_key] = os.environ[proxy_key]


def _validate_session_id(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = str(raw).strip()
    if not cleaned or not _SAFE_SESSION_ID_RE.fullmatch(cleaned):
        return None
    return cleaned


def _append_json_contract(prompt: str, schema: dict[str, Any]) -> str:
    schema_txt = json.dumps(schema, ensure_ascii=False)
    return (
        f"{prompt.rstrip()}\n\n"
        "【结构化输出硬性契约】\n"
        "请严格只输出一个合法 JSON 对象（不要加额外寒暄，遵循以下 JSON Schema）：\n"
        f"{schema_txt}\n"
    )


# ---------------------------------------------------------------------------
# 通用 macOS S2 Seatbelt 策略生成器（供 AGY / Claude Code / 自定义 CLI 共享）
# ---------------------------------------------------------------------------

def build_generic_seatbelt_policy(
    program: Path,
    staging: Path,
    *,
    home: Path,
    workspace: Path,
    sandbox: str = "read-only",
    allowed_write_subpaths: tuple[Path, ...] = (),
    blocked_peer_dirs: tuple[Path, ...] = (),
    extra_read_paths: tuple[Path, ...] = (),
    lock_process_exec: bool = False,
) -> str:
    """构建 macOS S2 单层 Seatbelt 策略：全局禁写、跨软件凭据互锁、按模式显式放行工作区。"""
    def lit(p: Path) -> str:
        return json.dumps(str(p.resolve()), ensure_ascii=False)

    sensitive_dirs = [
        home / ".ssh",
        home / ".aws",
        home / ".gnupg",
        home / ".netrc",
        home / ".npmrc",
        home / ".git-credentials",
        *blocked_peer_dirs,
    ]
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (literal "/dev/tty") (literal "/dev/dtracehelper"))',
    ]
    for wsub in allowed_write_subpaths:
        rules.append(f"(allow file-write* (subpath {lit(wsub)}))")

    if sandbox == "workspace-write":
        rules.append('(allow file-write* (literal "/dev/ptmx") (regex #"^/dev/ttys[0-9]+$"))')

    for sdir in sensitive_dirs:
        rules.append(f"(deny file-read* file-write* (subpath {lit(sdir)}))")

    if sandbox == "workspace-write":
        rules.append(f"(allow file-read* file-write* (subpath {lit(workspace)}))")
    else:
        rules.append(f"(allow file-read* (subpath {lit(workspace)}))")
        rules.append(f"(deny file-write* (subpath {lit(workspace)}))")
        if lock_process_exec:
            rules.append("(deny process-exec)")
            rules.append(f'(allow process-exec (literal {lit(program)}) (literal "/usr/bin/security"))')

    for ep in extra_read_paths:
        if ep.is_dir():
            rules.append(f"(allow file-read* (subpath {lit(ep)}))")
            rules.append(f"(deny file-write* (subpath {lit(ep)}))")
        else:
            rules.append(f"(allow file-read* (literal {lit(ep)}))")
            rules.append(f"(deny file-write* (literal {lit(ep)}))")

    rules.append(f"(allow file-read* file-write* (subpath {lit(staging)}))")
    rules.append(f"(deny file-write* (literal {lit(program)}))")
    rules.append("(deny network-inbound)")
    rules.append("(deny network-bind)")
    rules.append('(allow network-bind (local ip "localhost:*"))')
    rules.append('(allow network-inbound (local ip "localhost:*"))')
    return "\n".join(rules)


def build_agy_seatbelt_policy(
    program: Path,
    staging: Path,
    *,
    home: Path,
    workspace: Path,
    sandbox: str = "read-only",
    extra_read_paths: tuple[Path, ...] = (),
) -> str:
    """AGY 专属 S2 Seatbelt 策略（只读模式下额外锁死 process-exec，仅允许 agy 自身与 /usr/bin/security）。"""
    write_subs: list[Path] = [
        home / ".gemini/antigravity",
        home / ".gemini/antigravity-cli/logs",
    ]
    if sandbox == "workspace-write":
        write_subs.append(home / ".gemini/antigravity-cli/bin")
    return build_generic_seatbelt_policy(
        program,
        staging,
        home=home,
        workspace=workspace,
        sandbox=sandbox,
        allowed_write_subpaths=tuple(write_subs),
        blocked_peer_dirs=(home / ".codex", home / ".claude", home / ".dsh"),
        extra_read_paths=extra_read_paths,
        lock_process_exec=True,
    )


# ---------------------------------------------------------------------------
# 1. OpenAI Codex CLI 驱动（支持原生 exec 与 exec resume 多轮续聊）
# ---------------------------------------------------------------------------

def find_codex_executable(explicit: str | Path | None = None) -> Path | None:
    override = explicit or os.environ.get("AUTOLOOP_CODEX_EXECUTABLE")
    if override:
        return trusted_executable(Path(override).expanduser())
    candidates: list[Path] = []
    which_hit = shutil.which("codex")
    if which_hit:
        candidates.append(Path(which_hit))
    candidates.extend([
        Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
        Path("/Applications/Codex.app/Contents/Resources/codex"),
        Path("/opt/homebrew/bin/codex"),
        Path("/usr/local/bin/codex"),
        owner_home() / ".local" / "bin" / "codex",
    ])
    for cand in candidates:
        ok = trusted_executable(cand)
        if ok is not None:
            return ok
    return None


class CodexBridgeDriver:
    """封装本机 Codex CLI exec / exec resume 通道。"""

    runtime = "codex"
    label = RUNTIME_LABELS["codex"]
    capabilities = {
        "session_read": True,
        "native_resume": True,
        "structured_schema": True,
        "image_input": True,
        "model_override": True,
        "extra_read_dirs": True,
        "ro_sandbox": True,
        "rw_sandbox": True,
    }

    def __init__(self, paths: BridgePaths, *, executable: str | Path | None = None):
        self.paths = paths
        self._explicit_exe = executable

    def executable(self) -> Path | None:
        return find_codex_executable(self._explicit_exe)

    def probe(self) -> DriverStatus:
        exe = self.executable()
        default_model = read_codex_default_model(self.paths.codex_dir)
        if exe is None:
            return DriverStatus(
                runtime=self.runtime,
                label=self.label,
                installed=False,
                available=False,
                executable=None,
                signed_verified=None,
                auth_detected=False,
                model_discovery="config_toml_only",
                sandbox_strategy="codex_native_sandbox",
                default_model=default_model,
                models=[default_model] if default_model else [],
                capabilities=dict(self.capabilities),
                hint="未检测到本机 Codex CLI，请安装 ChatGPT/Codex 桌面应用或配置 AUTOLOOP_CODEX_EXECUTABLE。",
            )
        try:
            auth_ok = (self.paths.codex_dir / "auth.json").is_file()
        except OSError:
            auth_ok = False
        return DriverStatus(
            runtime=self.runtime,
            label=self.label,
            installed=True,
            available=auth_ok,
            executable=str(exe),
            signed_verified=None,
            auth_detected=auth_ok,
            model_discovery="config_toml_only",
            sandbox_strategy="codex_native_sandbox",
            default_model=default_model,
            models=[default_model] if default_model else [],
            capabilities=dict(self.capabilities),
            hint=(
                f"已检测到本机 Codex CLI（未做代码签名校验 · 检测到 auth.json · 支持 exec resume 续聊 · 默认模型：{default_model or '账号默认'}）"
                if auth_ok else
                "已检测到 Codex CLI，但未找到本机 auth.json（未登录），暂不可调用。"
            ),
        )

    def _run_codex_once(
        self,
        exe: Path,
        *,
        workspace: Path,
        prompt: str,
        schema: dict[str, Any],
        sandbox: str,
        chosen_model: str | None,
        image_paths: tuple[Path, ...],
        persist_thread: bool,
        resume_id: str | None,
        timeout_sec: int,
    ) -> PeerRunResult:
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="autoloop-codex-bridge-") as tmp_str:
            tmp_dir = Path(tmp_str)
            schema_file = tmp_dir / "schema.json"
            last_msg_file = tmp_dir / "last_message.txt"
            schema_file.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")

            if resume_id:
                argv = [
                    str(exe),
                    "-s", sandbox,
                    "-C", str(workspace),
                    "exec",
                    "resume",
                    "--skip-git-repo-check",
                    "--ignore-user-config",
                    "--ignore-rules",
                    "-c", 'web_search="disabled"',
                    "--json",
                    "--output-schema", str(schema_file),
                    "-o", str(last_msg_file),
                ]
                if not persist_thread:
                    argv.append("--ephemeral")
                if chosen_model:
                    argv.extend(["-m", chosen_model])
                for img in image_paths:
                    argv.extend(["-i", str(img)])
                argv.extend([resume_id, "-"])
            else:
                argv = [
                    str(exe),
                    "exec",
                    "-s", sandbox,
                    "-C", str(workspace),
                    "--skip-git-repo-check",
                    "--ignore-user-config",
                    "--ignore-rules",
                    "-c", 'web_search="disabled"',
                    "--json",
                    "--output-schema", str(schema_file),
                    "-o", str(last_msg_file),
                ]
                if not persist_thread:
                    argv.append("--ephemeral")
                if chosen_model:
                    argv.extend(["-m", chosen_model])
                for img in image_paths:
                    argv.extend(["-i", str(img)])
                argv.append("-")

            env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "HOME": str(self.paths.home),
                "CODEX_HOME": str(self.paths.codex_dir),
                "TMPDIR": str(tmp_dir),
                "LANG": "en_US.UTF-8",
                BRIDGE_DEPTH_ENV: str(current_bridge_depth() + 1),
            }
            _copy_proxy_env(env)

            try:
                proc = subprocess.run(
                    argv,
                    input=prompt.encode("utf-8"),
                    cwd=str(workspace),
                    env=env,
                    capture_output=True,
                    timeout=timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise DriverInvocationError("timeout", f"Codex 调用超过 {timeout_sec} 秒超时") from None
            except OSError as exc:
                raise DriverInvocationError("process_error", f"启动 Codex CLI 失败：{exc}") from None

            duration_ms = int((time.monotonic() - started) * 1000)
            stdout_text = proc.stdout.decode("utf-8", errors="replace")
            stderr_text = proc.stderr.decode("utf-8", errors="replace")

            thread_id = resume_id or ""
            last_agent_text = ""
            evidence: list[dict[str, Any]] = []
            for raw_line in stdout_text.splitlines():
                raw_line = raw_line.strip()
                if not raw_line.startswith("{"):
                    continue
                try:
                    ev = json.loads(raw_line)
                except ValueError:
                    continue
                etype = ev.get("type")
                if etype == "thread.started" and ev.get("thread_id"):
                    thread_id = str(ev["thread_id"])
                elif etype == "item.completed":
                    item = ev.get("item") or {}
                    itype = item.get("type")
                    if itype == "agent_message" and item.get("text"):
                        last_agent_text = str(item["text"])
                    elif itype in ("command_execution", "file_read", "file_change"):
                        evidence.append({
                            "type": itype,
                            "detail": str(item.get("command") or item.get("path") or "")[:240],
                            "exit_code": item.get("exit_code"),
                        })

            if last_msg_file.is_file():
                file_txt = last_msg_file.read_text(encoding="utf-8", errors="replace").strip()
                if file_txt:
                    last_agent_text = file_txt

            if proc.returncode != 0 and not last_agent_text:
                raise DriverInvocationError(
                    "nonzero_exit",
                    f"Codex CLI 异常退出（code={proc.returncode}）",
                    detail=(stderr_text or stdout_text)[-400:],
                )

            structured = _parse_json_reply(last_agent_text)
            return PeerRunResult(
                runtime=self.runtime,
                model=chosen_model or "codex-default",
                sandbox_mode=sandbox,
                session_id=thread_id,
                structured=structured,
                raw_text=last_agent_text,
                evidence=evidence[:25],
                duration_ms=duration_ms,
                resumed_from=resume_id or "",
            )

    def invoke(
        self,
        *,
        workspace: Path,
        prompt: str,
        schema: dict[str, Any],
        sandbox: str = "read-only",
        model: str | None = None,
        extra_read_paths: tuple[Path, ...] = (),
        image_paths: tuple[Path, ...] = (),
        persist_thread: bool = True,
        resume_session_id: str | None = None,
        timeout_sec: int = 180,
    ) -> PeerRunResult:
        del extra_read_paths
        check_not_recursive()
        exe = self.executable()
        if exe is None:
            raise DriverInvocationError("provider_unavailable", "本机未找到可用的 Codex CLI")
        if sandbox not in ("read-only", "workspace-write"):
            raise DriverInvocationError("invalid_sandbox", f"不支持的沙箱模式：{sandbox}")

        chosen_model = model or read_codex_default_model(self.paths.codex_dir)
        if chosen_model and not SAFE_MODEL_SLUG_RE.fullmatch(chosen_model):
            raise DriverInvocationError("invalid_model", f"非法模型名：{chosen_model}")

        valid_resume = _validate_session_id(resume_session_id)
        if valid_resume:
            try:
                return self._run_codex_once(
                    exe,
                    workspace=workspace,
                    prompt=prompt,
                    schema=schema,
                    sandbox=sandbox,
                    chosen_model=chosen_model,
                    image_paths=image_paths,
                    persist_thread=persist_thread,
                    resume_id=valid_resume,
                    timeout_sec=timeout_sec,
                )
            except DriverInvocationError as exc:
                if exc.code == "timeout":
                    raise
                # 原线程已归档或不可恢复时，自动平滑回退到新线程续接（上下文已由上层打包携带）
        return self._run_codex_once(
            exe,
            workspace=workspace,
            prompt=prompt,
            schema=schema,
            sandbox=sandbox,
            chosen_model=chosen_model,
            image_paths=image_paths,
            persist_thread=persist_thread,
            resume_id=None,
            timeout_sec=timeout_sec,
        )


# ---------------------------------------------------------------------------
# 2. Google Antigravity CLI（agy）驱动 + Apple 签名核验 + S2 Seatbelt
# ---------------------------------------------------------------------------

def find_agy_executable(explicit: str | Path | None = None) -> Path | None:
    override = explicit or os.environ.get("AUTOLOOP_ANTIGRAVITY_EXECUTABLE")
    if override:
        return trusted_executable(Path(override).expanduser())
    candidates = [
        owner_home() / ".local" / "share" / "autoloop" / "antigravity" / "agy",
        Path("/Applications/Antigravity.app/Contents/Resources/app/bin/agy"),
        Path("/Applications/Gemini.app/Contents/Helpers/agy"),
    ]
    which_hit = shutil.which("agy")
    if which_hit:
        candidates.append(Path(which_hit))
    for cand in candidates:
        ok = trusted_executable(cand)
        if ok is not None:
            return ok
    return None


def verify_google_codesign(candidate: Path) -> bool:
    if sys.platform != "darwin" or not _CODESIGN_EXEC.is_file():
        return False
    requirement = (
        'anchor apple generic and (identifier "cli" or identifier "agy")'
        ' and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
        ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
        ' and certificate leaf[subject.OU] = "EQHXZ8M8AV"'
    )
    try:
        res = subprocess.run(
            [str(_CODESIGN_EXEC), "--verify", "--strict", "--all-architectures",
             "--test-requirement", f"={requirement}", "--", str(candidate)],
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def parse_agy_models(raw_output: str) -> list[str]:
    slugs: list[str] = []
    seen: set[str] = set()
    for line in str(raw_output or "").splitlines():
        seg = _ANSI_RE.sub("", line.split("\r")[-1]).strip()
        if not seg or seg.startswith(("Fetching", "Model", "---")):
            continue
        parts = re.split(r"\t+|\s{2,}", seg, maxsplit=1)
        if len(parts) < 2:
            continue
        slug = parts[0].strip()
        if SAFE_MODEL_SLUG_RE.fullmatch(slug) and slug not in seen:
            seen.add(slug)
            slugs.append(slug)
    return slugs


class AgyBridgeDriver:
    """封装本机 Google Antigravity CLI（支持 --resume 续聊、签名核验与 S2 Seatbelt 沙箱）。"""

    runtime = "antigravity"
    label = RUNTIME_LABELS["antigravity"]
    capabilities = {
        "session_read": True,
        "native_resume": True,
        "structured_schema": True,
        "image_input": True,
        "model_override": True,
        "extra_read_dirs": True,
        "ro_sandbox": True,
        "rw_sandbox": True,
    }

    def __init__(
        self,
        paths: BridgePaths,
        *,
        executable: str | Path | None = None,
        skip_codesign: bool = False,
    ):
        self.paths = paths
        self._explicit_exe = executable
        self._skip_codesign = skip_codesign

    def executable(self) -> Path | None:
        return find_agy_executable(self._explicit_exe)

    def discover_models(self, exe: Path) -> list[str]:
        try:
            res = subprocess.run(
                [str(exe), "models"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if res.returncode == 0:
                return parse_agy_models(res.stdout)
        except (OSError, subprocess.SubprocessError):
            pass
        return []

    def _pick_default_model(self, models: list[str]) -> str | None:
        for pref in _PREFERRED_AGY_MODELS:
            if pref in models:
                return pref
        return models[0] if models else None

    def probe(self) -> DriverStatus:
        exe = self.executable()
        if exe is None:
            return DriverStatus(
                runtime=self.runtime,
                label=self.label,
                installed=False,
                available=False,
                executable=None,
                signed_verified=None,
                auth_detected=None,
                model_discovery="live_cli_models",
                sandbox_strategy="single_seatbelt",
                default_model=None,
                models=[],
                capabilities=dict(self.capabilities),
                hint="未检测到本机 Antigravity CLI（agy），请检查安装路径或 AUTOLOOP_ANTIGRAVITY_EXECUTABLE。",
            )
        signed = True if self._skip_codesign else verify_google_codesign(exe)
        if not signed:
            return DriverStatus(
                runtime=self.runtime,
                label=self.label,
                installed=True,
                available=False,
                executable=str(exe),
                signed_verified=False,
                auth_detected=None,
                model_discovery="live_cli_models",
                sandbox_strategy="single_seatbelt",
                default_model=None,
                models=[],
                capabilities=dict(self.capabilities),
                hint="Antigravity CLI 未通过 Apple Google Team ID (EQHXZ8M8AV) 代码签名核验，已拒绝执行。",
            )
        models = self.discover_models(exe)
        default_model = self._pick_default_model(models)
        seatbelt_ok = self._skip_codesign or (sys.platform == "darwin" and _SANDBOX_EXEC.is_file())
        return DriverStatus(
            runtime=self.runtime,
            label=self.label,
            installed=True,
            available=bool(models) and seatbelt_ok,
            executable=str(exe),
            signed_verified=True,
            auth_detected=bool(models),
            model_discovery="live_cli_models",
            sandbox_strategy="single_seatbelt",
            default_model=default_model,
            models=models,
            capabilities=dict(self.capabilities),
            hint=(
                f"已连接本机 Antigravity CLI（Apple 签名通过 · 实时枚举 {len(models)} 个可用模型 · 支持 --resume 续聊 · S2 Seatbelt 强制沙箱）"
                if (models and seatbelt_ok) else
                "缺少 macOS sandbox-exec（Seatbelt 不可用），已禁止无沙箱调用。" if not seatbelt_ok else
                "已找到签名的 agy CLI，但未读到可用模型，请确认 Antigravity 登录状态。"
            ),
        )

    def _run_agy_once(
        self,
        exe: Path,
        *,
        workspace: Path,
        full_prompt: str,
        schema: dict[str, Any],
        sandbox: str,
        chosen_model: str,
        extra_read_paths: tuple[Path, ...],
        image_paths: tuple[Path, ...],
        resume_id: str | None,
        timeout_sec: int,
    ) -> PeerRunResult:
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="autoloop-agy-bridge-", dir="/private/tmp") as tmp_str:
            staging = Path(tmp_str).resolve()
            settings_path = staging / "settings.json"
            schema_path = staging / "schema.json"
            policy_path = staging / "policy.sb"

            is_rw = sandbox == "workspace-write"
            trusted_ws = [str(workspace), *[str(p if p.is_dir() else p.parent) for p in extra_read_paths]]
            settings = {
                "allowNonWorkspaceAccess": bool(extra_read_paths or image_paths),
                "disableSlashCommands": True,
                "useG1Credits": False,
                "enableTerminalSandbox": False,
                "trustedWorkspaces": sorted(set(trusted_ws)),
                "agentMode": "accept-edits" if is_rw else "plan",
                "toolPermission": "always-proceed",
                "permissions": {
                    "allow": ["read_file(*)", "write_file(*)", "command(*)"] if is_rw else ["read_file(*)"],
                    "ask": [],
                    "deny": (
                        ["read_url(*)", "execute_url(*)", "mcp(*)"]
                        if is_rw else
                        ["write_file(*)", "command(*)", "unsandboxed(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]
                    ),
                },
            }
            settings_path.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
            schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")

            cmd: list[str] = []
            if not self._skip_codesign:
                if sys.platform != "darwin" or not _SANDBOX_EXEC.is_file():
                    raise DriverInvocationError(
                        "sandbox_unavailable",
                        "缺少 macOS sandbox-exec（Seatbelt 不可用），拒绝在无沙箱保护下启动 Antigravity CLI。",
                    )
                policy_text = build_agy_seatbelt_policy(
                    exe,
                    staging,
                    home=self.paths.home,
                    workspace=workspace,
                    sandbox=sandbox,
                    extra_read_paths=tuple(dict.fromkeys((*extra_read_paths, *image_paths))),
                )
                policy_path.write_text(policy_text, encoding="utf-8")
                cmd.extend([str(_SANDBOX_EXEC), "-f", str(policy_path)])

            cmd.extend([
                str(exe),
                "--settings", str(settings_path),
                "--disable-slash-commands",
                "--model", chosen_model,
                "--print=",
                "--input-format", "stream-json",
                "--output-format", "stream-json",
                "--json-schema", str(schema_path),
                "--print-timeout", f"{timeout_sec}s",
                "--log-file", str(staging / "cli.log"),
            ])
            if resume_id:
                cmd.extend(["--resume", resume_id])
            if is_rw:
                cmd.extend(["--mode", "accept-edits"])

            packet = (json.dumps({"event": "user", "message": {"content": full_prompt}}, ensure_ascii=False) + "\n").encode("utf-8")
            env = {
                "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" if is_rw else "/usr/bin:/bin",
                "HOME": str(self.paths.home),
                "TMPDIR": str(staging),
                "LANG": "en_US.UTF-8",
                "PYTHONDONTWRITEBYTECODE": "1",
                BRIDGE_DEPTH_ENV: str(current_bridge_depth() + 1),
            }
            _copy_proxy_env(env)

            try:
                proc = subprocess.run(
                    cmd,
                    input=packet,
                    cwd=str(workspace),
                    env=env,
                    capture_output=True,
                    timeout=timeout_sec + 10,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise DriverInvocationError("timeout", f"Antigravity 调用超过 {timeout_sec} 秒超时") from None
            except OSError as exc:
                raise DriverInvocationError("process_error", f"启动 Antigravity CLI 失败：{exc}") from None

            duration_ms = int((time.monotonic() - started) * 1000)
            stdout_text = proc.stdout.decode("utf-8", errors="replace")
            stderr_text = proc.stderr.decode("utf-8", errors="replace")

            conv_id = resume_id or ""
            final_text = ""
            result_obj: Any = None
            evidence: list[dict[str, Any]] = []
            seen_reads: set[str] = set()

            for raw_line in stdout_text.splitlines():
                raw_line = raw_line.strip()
                if not raw_line.startswith("{"):
                    continue
                try:
                    ev = json.loads(raw_line)
                except ValueError:
                    continue
                etype = ev.get("event")
                if etype == "init" and ev.get("conversation_id"):
                    conv_id = str(ev["conversation_id"])
                elif etype == "step_update":
                    step = ev.get("step") or {}
                    tool_name = str(step.get("tool") or step.get("name") or "")
                    args = step.get("args") or step.get("arguments") or {}
                    if isinstance(args, dict):
                        fpath = args.get("Path") or args.get("path") or args.get("TargetFile")
                        if fpath and str(fpath) not in seen_reads:
                            seen_reads.add(str(fpath))
                            sha = _safe_file_sha256(Path(str(fpath)))
                            evidence.append({"tool": tool_name or "read_file", "path": str(fpath), "sha256": sha})
                elif etype == "result":
                    res = ev.get("result") or {}
                    if res.get("error"):
                        raise DriverInvocationError("provider_error", f"Antigravity 返回错误：{res['error']}")
                    result_obj = res.get("structured_output") or res.get("output") or res.get("response") or res.get("text")
                    if isinstance(result_obj, dict):
                        final_text = json.dumps(result_obj, ensure_ascii=False)
                    elif isinstance(result_obj, str):
                        final_text = result_obj

            if proc.returncode != 0 and not final_text:
                raise DriverInvocationError(
                    "nonzero_exit",
                    f"Antigravity CLI 异常退出（code={proc.returncode}）",
                    detail=(stderr_text or stdout_text)[-400:],
                )

            structured = result_obj if isinstance(result_obj, dict) else _parse_json_reply(final_text)
            return PeerRunResult(
                runtime=self.runtime,
                model=chosen_model,
                sandbox_mode=sandbox,
                session_id=conv_id,
                structured=structured,
                raw_text=final_text,
                evidence=evidence[:25],
                duration_ms=duration_ms,
                resumed_from=resume_id or "",
            )

    def invoke(
        self,
        *,
        workspace: Path,
        prompt: str,
        schema: dict[str, Any],
        sandbox: str = "read-only",
        model: str | None = None,
        extra_read_paths: tuple[Path, ...] = (),
        image_paths: tuple[Path, ...] = (),
        persist_thread: bool = True,
        resume_session_id: str | None = None,
        timeout_sec: int = 180,
    ) -> PeerRunResult:
        del persist_thread
        check_not_recursive()
        exe = self.executable()
        if exe is None:
            raise DriverInvocationError("provider_unavailable", "本机未找到可用的 Antigravity CLI")
        if not self._skip_codesign and not verify_google_codesign(exe):
            raise DriverInvocationError("codesign_failed", "Antigravity CLI 代码签名核验失败")
        if sandbox not in ("read-only", "workspace-write"):
            raise DriverInvocationError("invalid_sandbox", f"不支持的沙箱模式：{sandbox}")

        chosen_model = model
        if not chosen_model:
            models = self.discover_models(exe)
            chosen_model = self._pick_default_model(models) or "gemini-4-carbon-high"
        if not SAFE_MODEL_SLUG_RE.fullmatch(chosen_model):
            raise DriverInvocationError("invalid_model", f"非法模型名：{chosen_model}")

        full_prompt = prompt
        if image_paths:
            img_lines = "\n".join(f"- {p}" for p in image_paths)
            full_prompt += f"\n\n[附加只读图片文件，可用 read_file 直接查看]\n{img_lines}"

        valid_resume = _validate_session_id(resume_session_id)
        if valid_resume:
            try:
                return self._run_agy_once(
                    exe,
                    workspace=workspace,
                    full_prompt=full_prompt,
                    schema=schema,
                    sandbox=sandbox,
                    chosen_model=chosen_model,
                    extra_read_paths=extra_read_paths,
                    image_paths=image_paths,
                    resume_id=valid_resume,
                    timeout_sec=timeout_sec,
                )
            except DriverInvocationError as exc:
                if exc.code in ("timeout", "sandbox_unavailable"):
                    raise
        return self._run_agy_once(
            exe,
            workspace=workspace,
            full_prompt=full_prompt,
            schema=schema,
            sandbox=sandbox,
            chosen_model=chosen_model,
            extra_read_paths=extra_read_paths,
            image_paths=image_paths,
            resume_id=None,
            timeout_sec=timeout_sec,
        )


# ---------------------------------------------------------------------------
# 3. Anthropic Claude Code CLI 驱动 + S2 Seatbelt 禁写沙箱
# ---------------------------------------------------------------------------

def find_claude_executable(explicit: str | Path | None = None) -> Path | None:
    override = explicit or os.environ.get("AUTOLOOP_CLAUDE_EXECUTABLE")
    if override:
        return trusted_executable(Path(override).expanduser())
    candidates: list[Path] = []
    which_hit = shutil.which("claude")
    if which_hit:
        candidates.append(Path(which_hit))
    candidates.extend([
        owner_home() / ".local" / "bin" / "claude",
        Path("/opt/homebrew/bin/claude"),
        Path("/usr/local/bin/claude"),
    ])
    for cand in candidates:
        ok = trusted_executable(cand)
        if ok is not None:
            return ok
    return None


class ClaudeBridgeDriver:
    """封装本机 Claude Code CLI（-p --output-format json --strict-mcp-config，支持 -r 续聊与 S2 Seatbelt 禁写）。"""

    runtime = "claude_code"
    label = RUNTIME_LABELS["claude_code"]
    capabilities = {
        "session_read": True,
        "native_resume": True,
        "structured_schema": True,
        "image_input": True,
        "model_override": True,
        "extra_read_dirs": True,
        "ro_sandbox": True,
        "rw_sandbox": True,
    }

    def __init__(
        self,
        paths: BridgePaths,
        *,
        executable: str | Path | None = None,
        skip_sandbox: bool = False,
    ):
        self.paths = paths
        self._explicit_exe = executable
        self._skip_sandbox = skip_sandbox

    def executable(self) -> Path | None:
        return find_claude_executable(self._explicit_exe)

    def _detect_auth(self, exe: Path) -> bool:
        if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            return True
        # 只检查 settings.json 是否存在 env 认证键名，绝不读取键值本身
        cfg = self.paths.claude_dir / "settings.json"
        try:
            if cfg.is_file():
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
                env_map = data.get("env") if isinstance(data, dict) else None
                if isinstance(env_map, dict) and (env_map.get("ANTHROPIC_AUTH_TOKEN") or env_map.get("ANTHROPIC_API_KEY")):
                    return True
        except (OSError, ValueError):
            pass
        try:
            res = subprocess.run(
                [str(exe), "auth", "status"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0 and '"loggedIn":true' in res.stdout.replace(" ", ""):
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        return False

    def probe(self) -> DriverStatus:
        exe = self.executable()
        default_model = read_claude_default_model(self.paths.claude_dir)
        if exe is None:
            return DriverStatus(
                runtime=self.runtime,
                label=self.label,
                installed=False,
                available=False,
                executable=None,
                signed_verified=None,
                auth_detected=False,
                model_discovery="claude_settings_json",
                sandbox_strategy="single_seatbelt_plus_plan_tools",
                default_model=default_model,
                models=[default_model] if default_model else [],
                capabilities=dict(self.capabilities),
                hint="未检测到本机 Claude Code CLI（claude），安装后即可自动接入多端总线。",
            )
        auth_ok = self._detect_auth(exe)
        seatbelt_ok = self._skip_sandbox or (sys.platform == "darwin" and _SANDBOX_EXEC.is_file())
        return DriverStatus(
            runtime=self.runtime,
            label=self.label,
            installed=True,
            available=auth_ok and seatbelt_ok,
            executable=str(exe),
            signed_verified=None,
            auth_detected=auth_ok,
            model_discovery="claude_settings_json",
            sandbox_strategy="single_seatbelt_plus_plan_tools",
            default_model=default_model,
            models=[default_model] if default_model else ["sonnet", "opus"],
            capabilities=dict(self.capabilities),
            hint=(
                f"已连接本机 Claude Code CLI（已登录 · 支持 --resume 续聊 · S2 Seatbelt + 只读工具白名单 · 默认模型：{default_model or 'sonnet/账号默认'}）"
                if (auth_ok and seatbelt_ok) else
                "缺少 macOS sandbox-exec（Seatbelt 不可用），已禁止无沙箱调用。" if not seatbelt_ok else
                "已检测到 Claude Code CLI，但尚未登录（请运行 `claude auth login` 或配置 ANTHROPIC_API_KEY）。"
            ),
        )

    def _run_claude_once(
        self,
        exe: Path,
        *,
        workspace: Path,
        full_prompt: str,
        sandbox: str,
        chosen_model: str | None,
        extra_read_paths: tuple[Path, ...],
        image_paths: tuple[Path, ...],
        resume_id: str | None,
        timeout_sec: int,
    ) -> PeerRunResult:
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="autoloop-claude-bridge-", dir="/private/tmp") as tmp_str:
            staging = Path(tmp_str).resolve()
            policy_path = staging / "policy.sb"
            is_rw = sandbox == "workspace-write"

            cmd: list[str] = []
            if not self._skip_sandbox:
                if sys.platform != "darwin" or not _SANDBOX_EXEC.is_file():
                    raise DriverInvocationError(
                        "sandbox_unavailable",
                        "缺少 macOS sandbox-exec（Seatbelt 不可用），拒绝在无沙箱保护下启动 Claude Code CLI。",
                    )
                policy_text = build_generic_seatbelt_policy(
                    exe,
                    staging,
                    home=self.paths.home,
                    workspace=workspace,
                    sandbox=sandbox,
                    allowed_write_subpaths=(self.paths.claude_dir,),
                    blocked_peer_dirs=(self.paths.codex_dir, self.paths.agy_data_dir, self.paths.dsh_dir),
                    extra_read_paths=tuple(dict.fromkeys((*extra_read_paths, *image_paths))),
                    lock_process_exec=False,
                )
                policy_path.write_text(policy_text, encoding="utf-8")
                cmd.extend([str(_SANDBOX_EXEC), "-f", str(policy_path)])

            cmd.extend([
                str(exe),
                "-p",
                "--output-format", "json",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--permission-mode", "acceptEdits" if is_rw else "plan",
                "--tools", "default" if is_rw else "Read,Glob,Grep",
            ])
            if chosen_model:
                cmd.extend(["--model", chosen_model])
            if resume_id:
                cmd.extend(["-r", resume_id])
            for ep in dict.fromkeys((*extra_read_paths, *image_paths)):
                add_d = ep if ep.is_dir() else ep.parent
                cmd.extend(["--add-dir", str(add_d)])

            env = {
                "PATH": os.environ.get("PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"),
                "HOME": str(self.paths.home),
                "TMPDIR": str(staging),
                "LANG": "en_US.UTF-8",
                BRIDGE_DEPTH_ENV: str(current_bridge_depth() + 1),
            }
            for auth_key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
                if auth_key in os.environ:
                    env[auth_key] = os.environ[auth_key]
            _copy_proxy_env(env)

            try:
                proc = subprocess.run(
                    cmd,
                    input=full_prompt.encode("utf-8"),
                    cwd=str(workspace),
                    env=env,
                    capture_output=True,
                    timeout=timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise DriverInvocationError("timeout", f"Claude Code 调用超过 {timeout_sec} 秒超时") from None
            except OSError as exc:
                raise DriverInvocationError("process_error", f"启动 Claude Code CLI 失败：{exc}") from None

            duration_ms = int((time.monotonic() - started) * 1000)
            stdout_text = proc.stdout.decode("utf-8", errors="replace").strip()
            stderr_text = proc.stderr.decode("utf-8", errors="replace").strip()

            sess_id = resume_id or ""
            raw_reply = stdout_text
            structured: dict[str, Any] = {}
            if stdout_text.startswith("{"):
                try:
                    envelope = json.loads(stdout_text)
                    if isinstance(envelope, dict):
                        sess_id = str(envelope.get("session_id") or sess_id)
                        if envelope.get("is_error"):
                            raise DriverInvocationError(
                                "provider_error",
                                f"Claude Code 返回错误：{envelope.get('result') or 'unknown'}",
                            )
                        if isinstance(envelope.get("structured_output"), dict):
                            structured = envelope["structured_output"]
                            raw_reply = json.dumps(structured, ensure_ascii=False)
                        elif "result" in envelope:
                            res_val = envelope["result"]
                            if isinstance(res_val, dict):
                                structured = res_val
                                raw_reply = json.dumps(res_val, ensure_ascii=False)
                            else:
                                raw_reply = str(res_val or "")
                except ValueError:
                    pass

            if proc.returncode != 0 and not raw_reply:
                raise DriverInvocationError(
                    "nonzero_exit",
                    f"Claude Code CLI 异常退出（code={proc.returncode}）",
                    detail=(stderr_text or stdout_text)[-400:],
                )

            if not structured:
                structured = _parse_json_reply(raw_reply)
            return PeerRunResult(
                runtime=self.runtime,
                model=chosen_model or read_claude_default_model(self.paths.claude_dir) or "claude-default",
                sandbox_mode=sandbox,
                session_id=sess_id,
                structured=structured,
                raw_text=raw_reply,
                evidence=[],
                duration_ms=duration_ms,
                resumed_from=resume_id or "",
            )

    def invoke(
        self,
        *,
        workspace: Path,
        prompt: str,
        schema: dict[str, Any],
        sandbox: str = "read-only",
        model: str | None = None,
        extra_read_paths: tuple[Path, ...] = (),
        image_paths: tuple[Path, ...] = (),
        persist_thread: bool = True,
        resume_session_id: str | None = None,
        timeout_sec: int = 180,
    ) -> PeerRunResult:
        del persist_thread
        check_not_recursive()
        exe = self.executable()
        if exe is None:
            raise DriverInvocationError("provider_unavailable", "本机未找到可用的 Claude Code CLI")
        if sandbox not in ("read-only", "workspace-write"):
            raise DriverInvocationError("invalid_sandbox", f"不支持的沙箱模式：{sandbox}")
        if model and not SAFE_MODEL_SLUG_RE.fullmatch(model):
            raise DriverInvocationError("invalid_model", f"非法模型名：{model}")

        full_prompt = _append_json_contract(prompt, schema)
        if image_paths:
            img_lines = "\n".join(f"- {p}" for p in image_paths)
            full_prompt += f"\n[附加只读图片路径，可用 Read 工具直接查看]\n{img_lines}\n"

        valid_resume = _validate_session_id(resume_session_id)
        if valid_resume:
            try:
                return self._run_claude_once(
                    exe,
                    workspace=workspace,
                    full_prompt=full_prompt,
                    sandbox=sandbox,
                    chosen_model=model,
                    extra_read_paths=extra_read_paths,
                    image_paths=image_paths,
                    resume_id=valid_resume,
                    timeout_sec=timeout_sec,
                )
            except DriverInvocationError as exc:
                if exc.code in ("timeout", "sandbox_unavailable"):
                    raise
        return self._run_claude_once(
            exe,
            workspace=workspace,
            full_prompt=full_prompt,
            sandbox=sandbox,
            chosen_model=model,
            extra_read_paths=extra_read_paths,
            image_paths=image_paths,
            resume_id=None,
            timeout_sec=timeout_sec,
        )


# ---------------------------------------------------------------------------
# 4. DeepSeek Harness（dsh）驱动（原生 read-only / workspace-write + --session-id 续聊）
# ---------------------------------------------------------------------------

def find_dsh_executable(explicit: str | Path | None = None) -> Path | None:
    override = explicit or os.environ.get("AUTOLOOP_DSH_EXECUTABLE")
    if override:
        return trusted_executable(Path(override).expanduser())
    candidates: list[Path] = []
    which_hit = shutil.which("dsh")
    if which_hit:
        candidates.append(Path(which_hit))
    candidates.extend([
        owner_home() / ".local" / "bin" / "dsh",
        Path("/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"),
    ])
    for cand in candidates:
        ok = trusted_executable(cand)
        if ok is not None:
            return ok
    return None


class DshBridgeDriver:
    """封装本机 DeepSeek Harness CLI（dsh --profile headless --json，原生沙箱 + --session-id 续聊）。"""

    runtime = "deepseek"
    label = RUNTIME_LABELS["deepseek"]
    capabilities = {
        "session_read": True,
        "native_resume": True,
        "structured_schema": True,
        "image_input": False,
        "model_override": False,
        "extra_read_dirs": False,
        "ro_sandbox": True,
        "rw_sandbox": True,
    }

    def __init__(
        self,
        paths: BridgePaths,
        *,
        executable: str | Path | None = None,
        profile: str | None = None,
    ):
        self.paths = paths
        self._explicit_exe = executable
        self.profile = profile or os.environ.get("AUTOLOOP_DSH_PROFILE") or "headless"

    def executable(self) -> Path | None:
        return find_dsh_executable(self._explicit_exe)

    def _detect_headless_auth(self) -> bool:
        if os.environ.get("DEEPSEEK_API_KEY"):
            return True
        # 只做布尔存在性判断（检查 .credentials.yaml records 中是否实际落盘了 deepseek-official / llm-deepseek 凭据条目）
        cred_file = self.paths.dsh_dir / ".credentials.yaml"
        try:
            if cred_file.is_file():
                blob = cred_file.read_text(encoding="utf-8", errors="replace")
                if "deepseek-official" in blob or "llm-deepseek" in blob:
                    return True
        except OSError:
            pass
        return False

    def probe(self) -> DriverStatus:
        exe = self.executable()
        zstd_ok = can_decode_dsh_zstd(self.paths.home)
        caps = {**self.capabilities, "zstd_session_read": zstd_ok}
        if exe is None:
            return DriverStatus(
                runtime=self.runtime,
                label=self.label,
                installed=False,
                available=False,
                executable=None,
                signed_verified=None,
                auth_detected=False,
                model_discovery="dsh_profile_config",
                sandbox_strategy="dsh_native_permission_preset",
                default_model="deepseek-chat",
                models=[],
                capabilities=caps,
                hint="未检测到本机 DeepSeek Harness CLI（dsh），安装后即可自动接入多端总线。",
            )
        auth_ok = self._detect_headless_auth()
        has_sessions = (self.paths.dsh_dir / "sessions").is_dir()
        zstd_label = "Zstd 解码已就绪" if zstd_ok else "缺少 Zstd 解码器（需 Python 3.14+ / Node 22.15+ / zstd CLI）"
        return DriverStatus(
            runtime=self.runtime,
            label=self.label,
            installed=True,
            available=auth_ok,
            executable=str(exe),
            signed_verified=None,
            auth_detected=auth_ok,
            model_discovery="dsh_profile_config",
            sandbox_strategy="dsh_native_permission_preset",
            default_model="deepseek-default",
            models=["deepseek-default"] if auth_ok else [],
            capabilities=caps,
            hint=(
                f"已连接本机 DeepSeek Harness CLI（profile={self.profile} · 原生 read-only 沙箱 · 支持 --session-id 续聊 · {zstd_label}）"
                if auth_ok else
                f"已检测到 DeepSeek Harness CLI（本地会话历史={'存在' if has_sessions else '空'} · {zstd_label}），"
                "但 headless 路由尚未检测到 deepseek-official 凭据；在 DSH Web Models 页配置密钥或导出 DEEPSEEK_API_KEY 后即可跨端主动呼叫。"
            ),
        )

    def _run_dsh_once(
        self,
        exe: Path,
        *,
        workspace: Path,
        full_prompt: str,
        sandbox: str,
        resume_id: str | None,
        timeout_sec: int,
    ) -> PeerRunResult:
        started = time.monotonic()
        argv = [
            str(exe),
            "--profile", self.profile,
            "--json",
            "--permission-mode", sandbox,
            "--approval-policy", "never",
        ]
        if resume_id:
            argv.extend(["--session-id", resume_id])
        argv.append("-")

        env = {
            "PATH": os.environ.get("PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(self.paths.home),
            "DSH_HOME": str(self.paths.dsh_dir),
            "LANG": "en_US.UTF-8",
            BRIDGE_DEPTH_ENV: str(current_bridge_depth() + 1),
        }
        if "DEEPSEEK_API_KEY" in os.environ:
            env["DEEPSEEK_API_KEY"] = os.environ["DEEPSEEK_API_KEY"]
        _copy_proxy_env(env)

        try:
            proc = subprocess.run(
                argv,
                input=full_prompt.encode("utf-8"),
                cwd=str(workspace),
                env=env,
                capture_output=True,
                timeout=timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise DriverInvocationError("timeout", f"DeepSeek Harness 调用超过 {timeout_sec} 秒超时") from None
        except OSError as exc:
            raise DriverInvocationError("process_error", f"启动 DeepSeek Harness CLI 失败：{exc}") from None

        duration_ms = int((time.monotonic() - started) * 1000)
        stdout_text = proc.stdout.decode("utf-8", errors="replace")
        stderr_text = proc.stderr.decode("utf-8", errors="replace")

        sess_id = resume_id or ""
        final_text = ""
        evidence: list[dict[str, Any]] = []
        for raw_line in stdout_text.splitlines():
            raw_line = raw_line.strip()
            if not raw_line.startswith("{"):
                continue
            try:
                ev = json.loads(raw_line)
            except ValueError:
                continue
            etype = ev.get("type")
            if etype == "session" and ev.get("sessionId"):
                sess_id = str(ev["sessionId"])
            elif etype in ("tool_call", "tool"):
                evidence.append({"type": etype, "detail": str(ev.get("name") or "")[:120]})
            elif etype == "final":
                if ev.get("sessionId"):
                    sess_id = str(ev["sessionId"])
                reason = ev.get("reason") or {}
                if isinstance(reason, dict) and reason.get("kind") == "error":
                    err_obj = reason.get("error") or {}
                    code = str(err_obj.get("code") or "provider_error").lower()
                    msg = str(err_obj.get("message") or "DeepSeek Harness 执行错误")
                    raise DriverInvocationError(code, msg)
                final_text = str(ev.get("text") or "")

        if proc.returncode != 0 and not final_text:
            raise DriverInvocationError(
                "nonzero_exit",
                f"DeepSeek Harness CLI 异常退出（code={proc.returncode}）",
                detail=(stderr_text or stdout_text)[-400:],
            )

        structured = _parse_json_reply(final_text)
        return PeerRunResult(
            runtime=self.runtime,
            model="deepseek-default",
            sandbox_mode=sandbox,
            session_id=sess_id,
            structured=structured,
            raw_text=final_text,
            evidence=evidence[:25],
            duration_ms=duration_ms,
            resumed_from=resume_id or "",
        )

    def invoke(
        self,
        *,
        workspace: Path,
        prompt: str,
        schema: dict[str, Any],
        sandbox: str = "read-only",
        model: str | None = None,
        extra_read_paths: tuple[Path, ...] = (),
        image_paths: tuple[Path, ...] = (),
        persist_thread: bool = True,
        resume_session_id: str | None = None,
        timeout_sec: int = 180,
    ) -> PeerRunResult:
        del persist_thread
        check_not_recursive()
        exe = self.executable()
        if exe is None:
            raise DriverInvocationError("provider_unavailable", "本机未找到可用的 DeepSeek Harness CLI（dsh）")
        if sandbox not in ("read-only", "workspace-write"):
            raise DriverInvocationError("invalid_sandbox", f"不支持的沙箱模式：{sandbox}")
        if image_paths:
            raise DriverInvocationError(
                "unsupported_capability",
                "DeepSeek Harness headless 当前不支持原生图片附件审阅（image_input=false），请改用 codex / antigravity / claude_code 或移除截图路径。",
            )
        if model:
            raise DriverInvocationError(
                "unsupported_capability",
                f"DeepSeek Harness headless 模型由其 profile 配置决定，不支持单次覆盖 model={model!r}（model_override=false）。",
            )
        ws_resolved = workspace.resolve()
        outside_paths = [
            p for p in extra_read_paths
            if p.resolve() != ws_resolved and ws_resolved not in p.resolve().parents
        ]
        if outside_paths and sandbox == "read-only":
            raise DriverInvocationError(
                "unsupported_capability",
                f"DeepSeek Harness read-only 沙箱不支持放行主工作区外的附加目录（extra_read_dirs=false）：{outside_paths[0]}",
            )

        full_prompt = _append_json_contract(prompt, schema)
        valid_resume = _validate_session_id(resume_session_id)
        if valid_resume:
            try:
                return self._run_dsh_once(
                    exe,
                    workspace=workspace,
                    full_prompt=full_prompt,
                    sandbox=sandbox,
                    resume_id=valid_resume,
                    timeout_sec=timeout_sec,
                )
            except DriverInvocationError as exc:
                if exc.code in ("timeout", "missing_credential"):
                    raise
        return self._run_dsh_once(
            exe,
            workspace=workspace,
            full_prompt=full_prompt,
            sandbox=sandbox,
            resume_id=None,
            timeout_sec=timeout_sec,
        )


# ---------------------------------------------------------------------------
# 5. 声明式自定义 CLI 驱动（来自 harnesses.json，无需修改源码即可接入新软件）
# ---------------------------------------------------------------------------

class CustomCliBridgeDriver:
    """通用自定义 CLI 适配器：自动校验受信任可执行文件并在 macOS 下套用 S2 Seatbelt 沙箱。"""

    def __init__(
        self,
        paths: BridgePaths,
        spec: CustomHarnessSpec,
        *,
        skip_sandbox: bool = False,
    ):
        self.paths = paths
        self.spec = spec
        self.runtime = spec.id
        self.label = spec.label
        self._skip_sandbox = skip_sandbox
        self.capabilities = {
            "session_read": spec.sessions_jsonl_dir is not None,
            "native_resume": bool(spec.resume_flag),
            "structured_schema": True,
            "image_input": False,
            "model_override": bool(spec.model_flag),
            "extra_read_dirs": True,
            "ro_sandbox": True,
            "rw_sandbox": True,
        }

    def executable(self) -> Path | None:
        raw = Path(self.spec.executable).expanduser()
        if not raw.is_absolute():
            hit = shutil.which(self.spec.executable)
            if not hit:
                return None
            raw = Path(hit)
        return trusted_executable(raw)

    def _sandbox_ready(self) -> bool:
        return self._skip_sandbox or (sys.platform == "darwin" and _SANDBOX_EXEC.is_file())

    def probe(self) -> DriverStatus:
        exe = self.executable()
        seatbelt_ok = self._sandbox_ready()
        if exe is None:
            return DriverStatus(
                runtime=self.runtime,
                label=self.label,
                installed=False,
                available=False,
                executable=None,
                signed_verified=None,
                auth_detected=None,
                model_discovery="harnesses_json",
                sandbox_strategy="single_seatbelt",
                default_model=self.spec.default_model,
                models=[self.spec.default_model] if self.spec.default_model else [],
                capabilities=dict(self.capabilities),
                hint=f"自定义引擎 {self.label} 可执行文件不可用或未通过权限核验：{self.spec.executable}",
            )
        return DriverStatus(
            runtime=self.runtime,
            label=self.label,
            installed=True,
            available=seatbelt_ok,
            executable=str(exe),
            signed_verified=None,
            auth_detected=True,
            model_discovery="harnesses_json",
            sandbox_strategy="single_seatbelt",
            default_model=self.spec.default_model,
            models=[self.spec.default_model] if self.spec.default_model else [],
            capabilities=dict(self.capabilities),
            hint=(
                f"已通过 harnesses.json 接入自定义引擎 {self.label}（macOS S2 Seatbelt 强制沙箱保护）"
                if seatbelt_ok else
                f"当前平台缺少受验证的 macOS Seatbelt（sandbox-exec），已拒绝启用自定义引擎 {self.label}。"
            ),
        )

    def invoke(
        self,
        *,
        workspace: Path,
        prompt: str,
        schema: dict[str, Any],
        sandbox: str = "read-only",
        model: str | None = None,
        extra_read_paths: tuple[Path, ...] = (),
        image_paths: tuple[Path, ...] = (),
        persist_thread: bool = True,
        resume_session_id: str | None = None,
        timeout_sec: int = 180,
    ) -> PeerRunResult:
        del persist_thread
        check_not_recursive()
        exe = self.executable()
        if exe is None:
            raise DriverInvocationError("provider_unavailable", f"自定义引擎不可用：{self.label}")
        if sandbox not in ("read-only", "workspace-write"):
            raise DriverInvocationError("invalid_sandbox", f"不支持的沙箱模式：{sandbox}")
        if image_paths:
            raise DriverInvocationError(
                "unsupported_capability",
                f"自定义引擎 {self.label} 不支持原生图片附件审阅（image_input=false）。",
            )
        if not self._sandbox_ready():
            raise DriverInvocationError(
                "sandbox_unavailable",
                f"缺少可验证的 macOS Seatbelt（sandbox-exec），拒绝在无内核沙箱下启动自定义引擎 {self.label}。",
            )
        chosen_model = model or self.spec.default_model
        if chosen_model and not SAFE_MODEL_SLUG_RE.fullmatch(chosen_model):
            raise DriverInvocationError("invalid_model", f"非法模型名：{chosen_model}")

        full_prompt = _append_json_contract(prompt, schema)
        valid_resume = _validate_session_id(resume_session_id) if self.spec.resume_flag else None

        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix=f"autoloop-{self.runtime}-", dir="/private/tmp" if Path("/private/tmp").is_dir() else None) as tmp_str:
            staging = Path(tmp_str).resolve()
            cmd: list[str] = []
            if not self._skip_sandbox:
                write_subs = (self.paths.home / self.spec.state_subpath,) if self.spec.state_subpath else ()
                policy_path = staging / "policy.sb"
                policy_path.write_text(
                    build_generic_seatbelt_policy(
                        exe,
                        staging,
                        home=self.paths.home,
                        workspace=workspace,
                        sandbox=sandbox,
                        allowed_write_subpaths=write_subs,
                        blocked_peer_dirs=(self.paths.codex_dir, self.paths.agy_data_dir, self.paths.claude_dir, self.paths.dsh_dir),
                        extra_read_paths=extra_read_paths,
                    ),
                    encoding="utf-8",
                )
                cmd.extend([str(_SANDBOX_EXEC), "-f", str(policy_path)])

            base_args = self.spec.rw_args if sandbox == "workspace-write" else self.spec.ro_args
            cmd.extend([str(exe), *base_args])
            if chosen_model and self.spec.model_flag:
                cmd.extend([self.spec.model_flag, chosen_model])
            if valid_resume and self.spec.resume_flag:
                cmd.extend([self.spec.resume_flag, valid_resume])

            stdin_bytes: bytes | None = None
            if self.spec.prompt_via == "arg":
                cmd.append(full_prompt)
            else:
                stdin_bytes = full_prompt.encode("utf-8")

            env = {
                "PATH": os.environ.get("PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"),
                "HOME": str(self.paths.home),
                "TMPDIR": str(staging),
                "LANG": "en_US.UTF-8",
                BRIDGE_DEPTH_ENV: str(current_bridge_depth() + 1),
            }
            _copy_proxy_env(env)

            try:
                proc = subprocess.run(
                    cmd,
                    input=stdin_bytes,
                    cwd=str(workspace),
                    env=env,
                    capture_output=True,
                    timeout=timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise DriverInvocationError("timeout", f"{self.label} 调用超过 {timeout_sec} 秒超时") from None
            except OSError as exc:
                raise DriverInvocationError("process_error", f"启动 {self.label} 失败：{exc}") from None

            duration_ms = int((time.monotonic() - started) * 1000)
            stdout_text = proc.stdout.decode("utf-8", errors="replace").strip()
            stderr_text = proc.stderr.decode("utf-8", errors="replace").strip()
            if proc.returncode != 0 and not stdout_text:
                raise DriverInvocationError(
                    "nonzero_exit",
                    f"{self.label} 异常退出（code={proc.returncode}）",
                    detail=(stderr_text or stdout_text)[-400:],
                )

            structured = _parse_json_reply(stdout_text)
            sess_id = str(structured.get("session_id") or valid_resume or "")
            return PeerRunResult(
                runtime=self.runtime,
                model=chosen_model or f"{self.runtime}-default",
                sandbox_mode=sandbox,
                session_id=sess_id,
                structured=structured,
                raw_text=stdout_text,
                evidence=[],
                duration_ms=duration_ms,
                resumed_from=valid_resume or "",
            )


def build_driver_registry(
    paths: BridgePaths,
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建完整多引擎驱动注册表（4 个内置一等公民 + harnesses.json 自定义引擎 + 测试注入覆盖）。"""
    registry: dict[str, Any] = {
        "codex": CodexBridgeDriver(paths),
        "antigravity": AgyBridgeDriver(paths),
        "claude_code": ClaudeBridgeDriver(paths),
        "deepseek": DshBridgeDriver(paths),
    }
    for spec in load_custom_harness_specs(paths):
        registry[spec.id] = CustomCliBridgeDriver(paths, spec)
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                registry[k] = v
    return registry


def _safe_file_sha256(path: Path) -> str:
    try:
        if path.is_file() and path.stat().st_size <= 8 * 1024 * 1024:
            return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        pass
    return ""


def _parse_json_reply(text: str) -> dict[str, Any]:
    """容错解析模型返回的 JSON 文本（兼容围栏代码块、前后缀说明与纯文本兜底）。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return {"summary": "", "raw_reply": ""}
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cleaned)
    if m:
        try:
            parsed = json.loads(m.group(1))
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    # 尝试提取首个平衡大括号对象
    first = cleaned.find("{")
    last = cleaned.rfind("}")
    if first != -1 and last > first:
        try:
            parsed = json.loads(cleaned[first:last + 1])
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    return {"summary": cleaned[:300], "raw_reply": cleaned}
