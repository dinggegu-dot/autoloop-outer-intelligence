"""多引擎本地会话读取器：免前置动作直读 Codex、Antigravity、Claude Code、DeepSeek Harness 及自定义 JSONL 会话。

设计要点：
1. 严格按项目目录（及用户显式绑定的关联目录组 Linked Workspaces）隔离会话，绝不跨项目串读用户私人聊天；
2. 读取 SQLite WAL 数据库时先尝试标准只读连接，遇锁或含活跃 WAL 自动拷至瞬时临时目录读取，既不阻塞宿主软件也绝不读到陈旧数据；
3. Antigravity 实时步进直读 transcript.jsonl + Markdown Artifacts；Claude Code 按事件内真实 cwd 精准匹配中文目录；DeepSeek Harness 支持多帧 Zstd（0x28B52FFD）快速帧头索引与正文解码，并兼容明文 JSONL；
4. 所有提取正文在离开读取器前自动执行确定性本地凭据脱敏。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
from typing import Any, Iterable
from urllib.parse import unquote, urlparse

from . import BUILTIN_RUNTIMES, normalize_runtime
from .config import BridgePaths, CustomHarnessSpec, load_custom_harness_specs, redact_secrets


_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>")
_INTERNAL_PREFIXES = (
    "<heartbeat",
    "<environment_context>",
    "<turn_aborted>",
    "<CONTEXT_SUMMARY>",
    "<local-command-",
    "<command-name>",
)


@dataclass
class MessageTurn:
    role: str           # "user" | "assistant"
    text: str
    timestamp: str = ""
    index: int = 0


@dataclass
class SessionSnapshot:
    runtime: str
    session_id: str
    title: str
    workspace: str
    updated_at: float   # Unix timestamp (seconds)
    updated_iso: str
    message_count: int
    turns: list[MessageTurn] = field(default_factory=list)
    artifacts: list[dict[str, str]] = field(default_factory=list)
    redacted_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "runtime": self.runtime,
            "session_id": self.session_id,
            "title": self.title,
            "workspace": self.workspace,
            "updated_at": self.updated_at,
            "updated_iso": self.updated_iso,
            "message_count": self.message_count,
            "turns": [
                {"index": t.index, "role": t.role, "timestamp": t.timestamp, "text": t.text}
                for t in self.turns
            ],
            "artifacts": self.artifacts,
            "redacted_count": self.redacted_count,
        }


def _iso_from_ts(ts: float) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")


def _parse_iso_to_ts(raw: str | int | float | None) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    text = str(raw).strip()
    if not text:
        return 0.0
    if text.isdigit():
        val = float(text)
        return val / 1000.0 if val > 1e12 else val
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def _decode_file_uri(uri: str) -> str:
    if not uri:
        return ""
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        return str(Path(unquote(parsed.path)).expanduser())
    return str(Path(uri).expanduser())


def _normalize_workspace_group(primary: Path, linked: Iterable[Path] = ()) -> tuple[Path, ...]:
    out: list[Path] = [primary.expanduser().resolve()]
    seen = {out[0]}
    for item in linked:
        rp = Path(item).expanduser().resolve()
        if rp not in seen:
            seen.add(rp)
            out.append(rp)
    return tuple(out)


def _fast_git_root(path: Path) -> Path | None:
    """零子进程开销定位给定路径最近的 Git 仓库根（支持常规 .git 目录与 worktree/submodule .git 文件）。"""
    cur = path if path.is_dir() else path.parent
    for cand in (cur, *cur.parents):
        try:
            if (cand / ".git").exists():
                return cand
        except OSError:
            return None
    return None


def _path_match_score(target_ws: Path, candidate_path: str) -> int:
    """严格按与共享账本一致的规范化项目归属计算会话匹配分（精确同目录=1000，同属同一 Git 仓库=800，跨独立子仓库或未绑定目录=0）。"""
    if not candidate_path:
        return 0
    try:
        cand = Path(candidate_path).expanduser().resolve()
    except OSError:
        return 0
    if cand == target_ws:
        return 1000
    git_target = _fast_git_root(target_ws)
    git_cand = _fast_git_root(cand)
    if git_target is not None and git_cand is not None and git_target == git_cand:
        return 800
    return 0


def _group_match_score(workspaces: tuple[Path, ...], candidate_path: str) -> int:
    """计算候选路径与工作区组（主目录 + 关联绑定目录）的最佳匹配分。"""
    best = 0
    for idx, ws in enumerate(workspaces):
        sc = _path_match_score(ws, candidate_path)
        if idx > 0 and sc == 1000:
            sc = 920  # 关联绑定目录精确匹配略低于主目录精确匹配
        if sc > best:
            best = sc
    return best


def _open_sqlite_safe(db_path: Path):
    """安全只读打开可能处于活跃 WAL 状态的 SQLite 数据库（返回 (conn, temp_dir_or_None)）。"""
    try:
        if not db_path.is_file():
            return None, None
    except OSError:
        return None, None
    wal = Path(str(db_path) + "-wal")
    shm = Path(str(db_path) + "-shm")
    try:
        if not wal.exists() or wal.stat().st_size == 0:
            conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=1.0)
            conn.execute("SELECT 1")
            return conn, None
    except (sqlite3.Error, OSError):
        pass
    tmp = tempfile.TemporaryDirectory(prefix="threadline-db-ro-")
    try:
        dst = Path(tmp.name) / db_path.name
        shutil.copy2(db_path, dst)
        if wal.is_file():
            shutil.copy2(wal, Path(str(dst) + "-wal"))
        if shm.is_file():
            shutil.copy2(shm, Path(str(dst) + "-shm"))
        try:
            conn = sqlite3.connect(dst.as_uri() + "?mode=ro", uri=True, timeout=1.0)
            conn.execute("SELECT 1")
            return conn, tmp
        except sqlite3.Error:
            conn = sqlite3.connect(dst.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1.0)
            return conn, tmp
    except (sqlite3.Error, OSError):
        tmp.cleanup()
        return None, None


def _truncate_text(text: str, max_chars: int) -> str:
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    head = max_chars * 2 // 3
    tail = max_chars - head
    return f"{cleaned[:head]}\n...[省略 {len(cleaned) - max_chars} 字]...\n{cleaned[-tail:]}"


def _extract_content_blocks(content: Any) -> str:
    """统一提取字符串或 Anthropic/OpenAI/DSH 消息 content 数组中的可见文本块。"""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                itype = str(item.get("type") or "")
                if itype == "text" and item.get("text"):
                    parts.append(str(item["text"]))
                elif itype in ("image", "localImage"):
                    parts.append("[附图见原会话]")
        return "\n".join(p.strip() for p in parts if p and p.strip()).strip()
    return ""


# ---------------------------------------------------------------------------
# 1. OpenAI Codex 本机 SQLite 读取器
# ---------------------------------------------------------------------------

def list_codex_sessions(
    paths: BridgePaths,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    limit: int = 10,
    include_archived: bool = False,
    exclude_session_id: str | None = None,
) -> list[dict[str, Any]]:
    ws_group = _normalize_workspace_group(workspace, linked_workspaces)
    db_path = paths.codex_dir / "state_5.sqlite"
    conn, tmp = _open_sqlite_safe(db_path)
    if conn is None:
        return []
    matches: list[tuple[int, float, dict[str, Any]]] = []
    try:
        rows = conn.execute(
            "SELECT id, name, title, cwd, updated_at, archived, thread_source FROM threads"
        ).fetchall()
        for tid, name, title, cwd, updated_at, archived, source in rows:
            if exclude_session_id and tid == exclude_session_id:
                continue
            if not include_archived and archived:
                continue
            if source in ("guardian_review", "subagent"):
                continue
            score = _group_match_score(ws_group, cwd or "")
            if score <= 0:
                continue
            ts = _parse_iso_to_ts(updated_at)
            clean_title = " ".join(str(name or title or "未命名 Codex 线程").split())[:160]
            matches.append((
                score,
                ts,
                {
                    "runtime": "codex",
                    "session_id": str(tid),
                    "title": clean_title,
                    "workspace": str(cwd or ""),
                    "updated_at": ts,
                    "updated_iso": _iso_from_ts(ts),
                    "match_score": score,
                },
            ))
    except sqlite3.Error:
        return []
    finally:
        conn.close()
        if tmp is not None:
            tmp.cleanup()

    matches.sort(key=lambda item: (item[1] + (300.0 if item[0] >= 900 else 0.0)), reverse=True)
    return [item[2] for item in matches[:limit]]


def read_codex_session(
    paths: BridgePaths,
    session_meta: dict[str, Any],
    *,
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
) -> SessionSnapshot:
    db_path = paths.codex_dir / "thread_history_1.sqlite"
    conn, tmp = _open_sqlite_safe(db_path)
    recent: deque[MessageTurn] = deque(maxlen=max_turns)
    total = 0
    redacted_total = 0
    if conn is not None:
        try:
            cur = conn.execute(
                "SELECT item_json, created_at_ms FROM thread_items "
                "WHERE thread_id=? AND item_type IN ('userMessage','agentMessage') "
                "ORDER BY rollout_ordinal, created_at_ms",
                (session_meta["session_id"],),
            )
            for raw_json, created_ms in cur:
                try:
                    msg = json.loads(raw_json)
                except ValueError:
                    continue
                role = ""
                text = ""
                if msg.get("type") == "userMessage":
                    bits = []
                    for part in msg.get("content") or []:
                        ptype = part.get("type")
                        if ptype == "text":
                            body = str(part.get("text") or "")
                            if body.lstrip().startswith(_INTERNAL_PREFIXES):
                                continue
                            bits.append(body)
                        elif ptype in ("image", "localImage"):
                            bits.append("[附图见原会话]")
                    text = "\n".join(bits).strip()
                    role = "user"
                elif msg.get("text") and msg.get("phase") != "commentary":
                    text = str(msg["text"]).strip()
                    role = "assistant"
                if not role or not text:
                    continue
                total += 1
                safe_text, hits = redact_secrets(text)
                redacted_total += hits
                ts = (float(created_ms) / 1000.0) if created_ms else 0.0
                recent.append(MessageTurn(
                    role=role,
                    text=_truncate_text(safe_text, max_chars_per_turn),
                    timestamp=_iso_from_ts(ts),
                    index=total,
                ))
        except sqlite3.Error:
            pass
        finally:
            conn.close()
            if tmp is not None:
                tmp.cleanup()

    return SessionSnapshot(
        runtime="codex",
        session_id=session_meta["session_id"],
        title=session_meta["title"],
        workspace=session_meta["workspace"],
        updated_at=session_meta["updated_at"],
        updated_iso=session_meta["updated_iso"],
        message_count=total,
        turns=list(recent),
        artifacts=[],
        redacted_count=redacted_total,
    )


# ---------------------------------------------------------------------------
# 2. Google Antigravity 本机 DB + 实时 Transcript + Artifacts 读取器
# ---------------------------------------------------------------------------

def _load_agy_project_roots(paths: BridgePaths) -> dict[str, list[str]]:
    pdir = paths.agy_config_dir / "projects"
    mapping: dict[str, list[str]] = {}
    try:
        if not pdir.is_dir():
            return mapping
        files = list(pdir.glob("*.json"))
    except OSError:
        return mapping
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        pid = str(data.get("id") or f.stem)
        roots: list[str] = []
        resources = ((data.get("projectResources") or {}).get("resources")) or []
        for res in resources:
            if not isinstance(res, dict):
                continue
            uri = res.get("folderUri") or (res.get("gitFolder") or {}).get("folderUri")
            if uri:
                roots.append(_decode_file_uri(str(uri)))
        if roots:
            mapping[pid] = roots
    return mapping


def list_agy_sessions(
    paths: BridgePaths,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    limit: int = 10,
    exclude_session_id: str | None = None,
) -> list[dict[str, Any]]:
    ws_group = _normalize_workspace_group(workspace, linked_workspaces)
    db_path = paths.agy_data_dir / "conversation_summaries.db"
    conn, tmp = _open_sqlite_safe(db_path)
    if conn is None:
        return []
    project_roots = _load_agy_project_roots(paths)
    matches: list[tuple[int, float, dict[str, Any]]] = []
    try:
        rows = conn.execute(
            "SELECT conversation_id, title, preview, workspace_uris, project_id, "
            "last_modified_time, step_count, parent_conversation_id, killed "
            "FROM conversation_summaries"
        ).fetchall()
        for cid, title, preview, ws_uris_raw, project_id, last_mod, step_count, parent_id, killed in rows:
            if exclude_session_id and cid == exclude_session_id:
                continue
            if parent_id or killed:
                continue
            cand_paths: list[str] = []
            if ws_uris_raw:
                try:
                    parsed = json.loads(ws_uris_raw)
                    if isinstance(parsed, list):
                        cand_paths.extend(_decode_file_uri(str(u)) for u in parsed if u)
                except ValueError:
                    cand_paths.append(_decode_file_uri(str(ws_uris_raw)))
            if project_id and project_id in project_roots:
                cand_paths.extend(project_roots[project_id])

            best_score = 0
            best_ws = ""
            for cp in cand_paths:
                sc = _group_match_score(ws_group, cp)
                if sc > best_score:
                    best_score = sc
                    best_ws = cp
            if best_score <= 0:
                continue

            ts = _parse_iso_to_ts(last_mod)
            transcript = paths.agy_data_dir / "brain" / str(cid) / ".system_generated" / "logs" / "transcript.jsonl"
            if transcript.is_file():
                ts = max(ts, transcript.stat().st_mtime)

            clean_title = " ".join(str(title or preview or "未命名 Antigravity 对话").split())[:160]
            matches.append((
                best_score,
                ts,
                {
                    "runtime": "antigravity",
                    "session_id": str(cid),
                    "title": clean_title,
                    "workspace": best_ws,
                    "updated_at": ts,
                    "updated_iso": _iso_from_ts(ts),
                    "step_count": int(step_count or 0),
                    "match_score": best_score,
                },
            ))
    except sqlite3.Error:
        return []
    finally:
        conn.close()
        if tmp is not None:
            tmp.cleanup()

    matches.sort(key=lambda item: (item[1] + (300.0 if item[0] >= 900 else 0.0)), reverse=True)
    return [item[2] for item in matches[:limit]]


def _extract_agy_user_text(raw: str) -> str:
    m = _USER_REQ_RE.search(raw)
    if m:
        return m.group(1).strip()
    cleaned = raw.strip()
    if cleaned.startswith(_INTERNAL_PREFIXES):
        return ""
    return cleaned


def _read_agy_artifacts(brain_dir: Path, *, max_artifacts: int = 3, max_chars: int = 800) -> tuple[list[dict[str, str]], int]:
    artifacts: list[dict[str, str]] = []
    redacted_hits = 0
    if not brain_dir.is_dir():
        return artifacts, 0
    md_files = sorted(
        (p for p in brain_dir.glob("*.md") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for f in md_files[:max_artifacts]:
        try:
            body = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        safe, hits = redact_secrets(body)
        redacted_hits += hits
        artifacts.append({
            "name": f.name,
            "path": str(f),
            "updated_iso": _iso_from_ts(f.stat().st_mtime),
            "excerpt": _truncate_text(safe, max_chars),
        })
    return artifacts, redacted_hits


def read_agy_session(
    paths: BridgePaths,
    session_meta: dict[str, Any],
    *,
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
) -> SessionSnapshot:
    cid = session_meta["session_id"]
    brain_dir = paths.agy_data_dir / "brain" / cid
    transcript = brain_dir / ".system_generated" / "logs" / "transcript.jsonl"
    recent: deque[MessageTurn] = deque(maxlen=max_turns)
    total = 0
    redacted_total = 0

    if transcript.is_file():
        try:
            with transcript.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    stype = obj.get("type")
                    role = ""
                    text = ""
                    if stype == "USER_INPUT":
                        text = _extract_agy_user_text(str(obj.get("content") or ""))
                        role = "user"
                    elif stype == "PLANNER_RESPONSE":
                        body = str(obj.get("content") or "").strip()
                        if body:
                            text = body
                            role = "assistant"
                    if not role or not text:
                        continue
                    total += 1
                    safe_text, hits = redact_secrets(text)
                    redacted_total += hits
                    recent.append(MessageTurn(
                        role=role,
                        text=_truncate_text(safe_text, max_chars_per_turn),
                        timestamp=str(obj.get("created_at") or ""),
                        index=total,
                    ))
        except OSError:
            pass

    artifacts, art_hits = _read_agy_artifacts(brain_dir)
    redacted_total += art_hits

    return SessionSnapshot(
        runtime="antigravity",
        session_id=cid,
        title=session_meta["title"],
        workspace=session_meta["workspace"],
        updated_at=session_meta["updated_at"],
        updated_iso=session_meta["updated_iso"],
        message_count=total,
        turns=list(recent),
        artifacts=artifacts,
        redacted_count=redacted_total,
    )


# ---------------------------------------------------------------------------
# 3. Anthropic Claude Code 本机 JSONL 会话读取器（~/.claude/projects/*/*.jsonl）
# ---------------------------------------------------------------------------

def list_claude_sessions(
    paths: BridgePaths,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    limit: int = 10,
    exclude_session_id: str | None = None,
) -> list[dict[str, Any]]:
    """按事件内部真实 cwd 精准匹配中文/多级目录的 Claude Code 会话（自动排除 sidechain 子代理）。"""
    ws_group = _normalize_workspace_group(workspace, linked_workspaces)
    projects_dir = paths.claude_dir / "projects"
    try:
        if not projects_dir.is_dir():
            return []
        candidates = sorted(
            (
                p for p in projects_dir.glob("*/*.jsonl")
                if p.is_file() and not p.name.startswith("agent-")
            ),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:120]
    except OSError:
        return []

    matches: list[tuple[int, float, dict[str, Any]]] = []
    for jf in candidates:
        sid = jf.stem
        if exclude_session_id and sid == exclude_session_id:
            continue
        cwd = ""
        first_user_title = ""
        is_sidechain = False
        try:
            mtime = jf.stat().st_mtime
            with jf.open("r", encoding="utf-8", errors="replace") as fh:
                for idx, line in enumerate(fh):
                    if idx >= 40 and cwd and first_user_title:
                        break
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if obj.get("isSidechain") is True:
                        is_sidechain = True
                        break
                    if not cwd and isinstance(obj.get("cwd"), str):
                        cwd = obj["cwd"]
                    if obj.get("sessionId"):
                        sid = str(obj["sessionId"])
                    if not first_user_title and obj.get("type") == "user":
                        msg = obj.get("message") or {}
                        raw_txt = _extract_content_blocks(msg.get("content"))
                        if raw_txt and not raw_txt.lstrip().startswith(_INTERNAL_PREFIXES):
                            safe_t, _ = redact_secrets(raw_txt)
                            first_user_title = " ".join(safe_t.split())[:120]
        except OSError:
            continue

        if is_sidechain or (exclude_session_id and sid == exclude_session_id):
            continue
        score = _group_match_score(ws_group, cwd)
        if score <= 0:
            continue
        matches.append((
            score,
            mtime,
            {
                "runtime": "claude_code",
                "session_id": sid,
                "title": first_user_title or "未命名 Claude Code 会话",
                "workspace": cwd,
                "updated_at": mtime,
                "updated_iso": _iso_from_ts(mtime),
                "file_path": str(jf),
                "match_score": score,
            },
        ))

    matches.sort(key=lambda item: (item[1] + (300.0 if item[0] >= 900 else 0.0)), reverse=True)
    return [item[2] for item in matches[:limit]]


def read_claude_session(
    paths: BridgePaths,
    session_meta: dict[str, Any],
    *,
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
) -> SessionSnapshot:
    del paths
    jf = Path(str(session_meta.get("file_path") or ""))
    recent: deque[MessageTurn] = deque(maxlen=max_turns)
    total = 0
    redacted_total = 0
    if jf.is_file():
        try:
            with jf.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line.startswith("{"):
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if obj.get("isSidechain") is True:
                        continue
                    etype = obj.get("type")
                    if etype not in ("user", "assistant"):
                        continue
                    msg = obj.get("message") or {}
                    text = _extract_content_blocks(msg.get("content"))
                    if not text or text.lstrip().startswith(_INTERNAL_PREFIXES):
                        continue
                    total += 1
                    safe_text, hits = redact_secrets(text)
                    redacted_total += hits
                    recent.append(MessageTurn(
                        role=str(etype),
                        text=_truncate_text(safe_text, max_chars_per_turn),
                        timestamp=str(obj.get("timestamp") or ""),
                        index=total,
                    ))
        except OSError:
            pass

    return SessionSnapshot(
        runtime="claude_code",
        session_id=session_meta["session_id"],
        title=session_meta["title"],
        workspace=session_meta["workspace"],
        updated_at=session_meta["updated_at"],
        updated_iso=session_meta["updated_iso"],
        message_count=total,
        turns=list(recent),
        artifacts=[],
        redacted_count=redacted_total,
    )


# ---------------------------------------------------------------------------
# 4. DeepSeek Harness（DSH）本机会话读取器（支持多帧 session.v4.jsonl.zstd 与明文 JSONL）
# ---------------------------------------------------------------------------

_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def _find_node_with_zstd(home: Path) -> Path | None:
    """定位本机支持 node:zlib zstdDecompressSync 的 Node.js（Node >= 22.15）。"""
    candidates: list[Path] = []
    which_node = shutil.which("node")
    if which_node:
        candidates.append(Path(which_node))
    # 扫描 ~/.local/node-*/bin/node 与常见 Homebrew 路径
    local_dir = home / ".local"
    if local_dir.is_dir():
        for p in sorted(local_dir.glob("node-*/bin/node"), reverse=True):
            candidates.append(p)
    candidates.extend([
        Path("/opt/homebrew/bin/node"),
        Path("/usr/local/bin/node"),
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def can_decode_dsh_zstd(home: Path) -> bool:
    """检查当前本机环境是否具备解码 DSH 多帧 Zstd 会话的能力（Python 3.14+ 标准库 / Node >=22.15 / zstd CLI）。"""
    try:
        from compression import zstd as _py_zstd  # type: ignore[import-not-found]
        del _py_zstd
        return True
    except Exception:
        pass
    if shutil.which("zstd"):
        return True
    node_bin = _find_node_with_zstd(home)
    if node_bin is not None:
        try:
            res = subprocess.run(
                [str(node_bin), "-e", 'process.exit(typeof require("node:zlib").zstdDecompressSync==="function"?0:1)'],
                capture_output=True,
                timeout=3,
                check=False,
            )
            if res.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False


def _decode_dsh_zstd_lines(file_path: Path, *, home: Path, max_frames: int = 0) -> list[str]:
    """解码 DeepSeek Harness 多帧拼接的 session.v4.jsonl.zstd（Python 3.14+ 标准库 -> 本机 Node 按帧极速解压 -> zstd CLI 回退）。"""
    try:
        raw = file_path.read_bytes()
    except OSError:
        return []
    if not raw:
        return []

    # 1. Python 3.14+ 标准库 compression.zstd
    try:
        from compression import zstd as py_zstd  # type: ignore[import-not-found]
        positions: list[int] = []
        idx = 0
        while True:
            pos = raw.find(_ZSTD_MAGIC, idx)
            if pos == -1:
                break
            positions.append(pos)
            idx = pos + 4
            if max_frames and len(positions) > max_frames:
                break
        lines: list[str] = []
        limit_n = max_frames if max_frames else len(positions)
        for k in range(min(limit_n, len(positions))):
            end = positions[k + 1] if k + 1 < len(positions) else len(raw)
            chunk = py_zstd.decompress(raw[positions[k]:end]).decode("utf-8", errors="replace")
            lines.extend(ln for ln in chunk.splitlines() if ln.strip())
        return lines
    except Exception:
        pass

    # 2. 本机 Node.js (node:zlib.zstdDecompressSync) 按 0x28B52FFD 帧边界精确解压（支持 max_frames 仅解头部）
    node_bin = _find_node_with_zstd(home)
    if node_bin is not None:
        js = (
            'const fs=require("node:fs"),zlib=require("node:zlib");'
            'if(typeof zlib.zstdDecompressSync!=="function")process.exit(2);'
            'const buf=fs.readFileSync(process.argv[1]);'
            'const maxF=parseInt(process.argv[2]||"0",10);'
            'const magic=Buffer.from([0x28,0xb5,0x2f,0xfd]);'
            'const offs=[];let i=0;'
            'while((i=buf.indexOf(magic,i))!==-1){offs.push(i);i+=4;if(maxF>0&&offs.length>maxF)break;}'
            'const lim=maxF>0?Math.min(maxF,offs.length):offs.length;'
            'for(let k=0;k<lim;k++){'
            'const end=k+1<offs.length?offs[k+1]:buf.length;'
            'try{process.stdout.write(zlib.zstdDecompressSync(buf.subarray(offs[k],end)).toString("utf8")+"\\n");}catch(e){}'
            '}'
        )
        try:
            proc = subprocess.run(
                [str(node_bin), "-e", js, str(file_path), str(max_frames)],
                capture_output=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                return [ln for ln in proc.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        except (OSError, subprocess.SubprocessError):
            pass

    # 3. 系统 zstd CLI 全量或截断回退（即使 max_frames > 0 也可安全截断前 N 行，杜绝会话发现漏检）
    zstd_bin = shutil.which("zstd")
    if zstd_bin:
        try:
            proc = subprocess.run([zstd_bin, "-dc", str(file_path)], capture_output=True, timeout=6, check=False)
            if proc.returncode == 0 and proc.stdout:
                all_lines = [ln for ln in proc.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
                return all_lines[:max_frames] if max_frames else all_lines
        except (OSError, subprocess.SubprocessError):
            pass
    return []


def _read_dsh_event_lines(session_dir: Path, *, home: Path, max_frames: int = 0) -> tuple[list[str], float]:
    """读取单个 DSH 会话目录下的事件行（优先明文 session*.jsonl，其次 session.v4.jsonl.zstd）。"""
    for plain_name in ("session.jsonl", "session.v4.jsonl"):
        plain = session_dir / plain_name
        if plain.is_file():
            try:
                mtime = plain.stat().st_mtime
                lines = [ln for ln in plain.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
                return (lines[:max_frames] if max_frames else lines), mtime
            except OSError:
                return [], 0.0
    zfile = session_dir / "session.v4.jsonl.zstd"
    if zfile.is_file():
        try:
            mtime = zfile.stat().st_mtime
        except OSError:
            mtime = 0.0
        return _decode_dsh_zstd_lines(zfile, home=home, max_frames=max_frames), mtime
    return [], 0.0


def list_dsh_sessions(
    paths: BridgePaths,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    limit: int = 10,
    exclude_session_id: str | None = None,
) -> list[dict[str, Any]]:
    """按事件头中的真实 cwd 列出 DeepSeek Harness（~/.dsh/sessions）匹配当前项目组的会话。"""
    ws_group = _normalize_workspace_group(workspace, linked_workspaces)
    sess_root = paths.dsh_dir / "sessions"
    try:
        if not sess_root.is_dir():
            return []
        cand_dirs: list[tuple[float, Path]] = []
        for sdir in sess_root.glob("*/session-*"):
            if not sdir.is_dir():
                continue
            marker = sdir / "session.v4.jsonl.zstd"
            if not marker.is_file():
                marker = sdir / "session.jsonl"
            if not marker.is_file():
                continue
            cand_dirs.append((marker.stat().st_mtime, sdir))
        cand_dirs.sort(key=lambda x: x[0], reverse=True)
    except OSError:
        return []

    matches: list[tuple[int, float, dict[str, Any]]] = []
    for mtime, sdir in cand_dirs[:45]:
        if exclude_session_id and sdir.name == exclude_session_id:
            continue
        # 仅解码前 20 帧即可拿到 session 头的真实 cwd、session/title 与首轮 user/message，极速低耗
        head_lines, _ = _read_dsh_event_lines(sdir, home=paths.home, max_frames=20)
        if not head_lines:
            continue
        sid = sdir.name
        cwd = ""
        title = ""
        first_user = ""
        is_subagent = False
        for ln in head_lines:
            if not ln.startswith("{"):
                continue
            try:
                obj = json.loads(ln)
            except ValueError:
                continue
            otype = obj.get("type")
            if otype == "session":
                sid = str(obj.get("id") or sid)
                cwd = str(obj.get("cwd") or "")
                if int(obj.get("delegationDepth") or 0) > 0:
                    is_subagent = True
                    break
            elif otype == "session/title":
                raw_t = str((obj.get("data") or {}).get("title") or "").strip()
                if raw_t:
                    safe_t, _ = redact_secrets(raw_t)
                    title = " ".join(safe_t.split())[:140]
            elif otype == "user/message" and not first_user:
                raw_u = _extract_content_blocks((obj.get("data") or {}).get("content"))
                if raw_u:
                    safe_u, _ = redact_secrets(raw_u)
                    first_user = " ".join(safe_u.split())[:120]

        if is_subagent or (exclude_session_id and sid == exclude_session_id):
            continue
        score = _group_match_score(ws_group, cwd)
        if score <= 0:
            continue
        matches.append((
            score,
            mtime,
            {
                "runtime": "deepseek",
                "session_id": sid,
                "title": title or first_user or "未命名 DeepSeek Harness 会话",
                "workspace": cwd,
                "updated_at": mtime,
                "updated_iso": _iso_from_ts(mtime),
                "session_dir": str(sdir),
                "match_score": score,
            },
        ))

    matches.sort(key=lambda item: (item[1] + (300.0 if item[0] >= 900 else 0.0)), reverse=True)
    return [item[2] for item in matches[:limit]]


def read_dsh_session(
    paths: BridgePaths,
    session_meta: dict[str, Any],
    *,
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
) -> SessionSnapshot:
    sdir = Path(str(session_meta.get("session_dir") or ""))
    lines, _ = _read_dsh_event_lines(sdir, home=paths.home, max_frames=0)
    recent: deque[MessageTurn] = deque(maxlen=max_turns)
    total = 0
    redacted_total = 0
    title = str(session_meta.get("title") or "未命名 DeepSeek Harness 会话")

    for ln in lines:
        if not ln.startswith("{"):
            continue
        try:
            obj = json.loads(ln)
        except ValueError:
            continue
        otype = obj.get("type")
        if otype == "session/title":
            raw_t = str((obj.get("data") or {}).get("title") or "").strip()
            if raw_t:
                safe_t, _ = redact_secrets(raw_t)
                title = " ".join(safe_t.split())[:140]
        elif otype == "user/message":
            text = _extract_content_blocks((obj.get("data") or {}).get("content"))
            if not text or text.lstrip().startswith(_INTERNAL_PREFIXES):
                continue
            total += 1
            safe_text, hits = redact_secrets(text)
            redacted_total += hits
            recent.append(MessageTurn(
                role="user",
                text=_truncate_text(safe_text, max_chars_per_turn),
                timestamp=_iso_from_ts(_parse_iso_to_ts(obj.get("time"))),
                index=total,
            ))
        elif otype == "assistant/message":
            msg = ((obj.get("data") or {}).get("message")) or {}
            text = _extract_content_blocks(msg.get("content"))
            if not text:
                continue
            total += 1
            safe_text, hits = redact_secrets(text)
            redacted_total += hits
            recent.append(MessageTurn(
                role="assistant",
                text=_truncate_text(safe_text, max_chars_per_turn),
                timestamp=_iso_from_ts(_parse_iso_to_ts(obj.get("time"))),
                index=total,
            ))

    return SessionSnapshot(
        runtime="deepseek",
        session_id=session_meta["session_id"],
        title=title,
        workspace=session_meta["workspace"],
        updated_at=session_meta["updated_at"],
        updated_iso=session_meta["updated_iso"],
        message_count=total,
        turns=list(recent),
        artifacts=[],
        redacted_count=redacted_total,
    )


# ---------------------------------------------------------------------------
# 5. 通用自定义引擎 JSONL 读取器（供 harnesses.json 接入任意未来软件）
# ---------------------------------------------------------------------------

def list_custom_jsonl_sessions(
    spec: CustomHarnessSpec,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    limit: int = 10,
    exclude_session_id: str | None = None,
) -> list[dict[str, Any]]:
    if spec.sessions_jsonl_dir is None or not spec.sessions_jsonl_dir.is_dir():
        return []
    ws_group = _normalize_workspace_group(workspace, linked_workspaces)
    try:
        files = sorted(
            (p for p in spec.sessions_jsonl_dir.rglob("*.jsonl") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:80]
    except OSError:
        return []

    matches: list[tuple[int, float, dict[str, Any]]] = []
    for jf in files:
        sid = jf.stem
        if exclude_session_id and sid == exclude_session_id:
            continue
        cwd = ""
        title = ""
        try:
            mtime = jf.stat().st_mtime
            with jf.open("r", encoding="utf-8", errors="replace") as fh:
                for idx, ln in enumerate(fh):
                    if idx >= 30 and cwd and title:
                        break
                    ln = ln.strip()
                    if not ln.startswith("{"):
                        continue
                    try:
                        obj = json.loads(ln)
                    except ValueError:
                        continue
                    sid = str(obj.get("session_id") or obj.get("sessionId") or obj.get("id") or sid)
                    if not cwd:
                        cwd = str(obj.get("cwd") or obj.get("workspace") or "")
                    if not title and obj.get("title"):
                        safe_t, _ = redact_secrets(str(obj["title"]))
                        title = " ".join(safe_t.split())[:120]
                    if not title and obj.get("role") == "user":
                        raw_u = _extract_content_blocks(obj.get("content") or obj.get("text") or "")
                        if raw_u:
                            safe_u, _ = redact_secrets(raw_u)
                            title = " ".join(safe_u.split())[:120]
        except OSError:
            continue

        score = _group_match_score(ws_group, cwd)
        if score <= 0:
            continue
        matches.append((
            score,
            mtime,
            {
                "runtime": spec.id,
                "session_id": sid,
                "title": title or f"未命名 {spec.label} 会话",
                "workspace": cwd,
                "updated_at": mtime,
                "updated_iso": _iso_from_ts(mtime),
                "file_path": str(jf),
                "match_score": score,
            },
        ))

    matches.sort(key=lambda item: (item[1] + (300.0 if item[0] >= 900 else 0.0)), reverse=True)
    return [item[2] for item in matches[:limit]]


def read_custom_jsonl_session(
    spec: CustomHarnessSpec,
    session_meta: dict[str, Any],
    *,
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
) -> SessionSnapshot:
    jf = Path(str(session_meta.get("file_path") or ""))
    recent: deque[MessageTurn] = deque(maxlen=max_turns)
    total = 0
    redacted_total = 0
    if jf.is_file():
        try:
            with jf.open("r", encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    ln = ln.strip()
                    if not ln.startswith("{"):
                        continue
                    try:
                        obj = json.loads(ln)
                    except ValueError:
                        continue
                    role = str(obj.get("role") or obj.get("type") or "").lower()
                    if role not in ("user", "assistant"):
                        continue
                    msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
                    text = _extract_content_blocks(msg.get("content") if "content" in msg else msg.get("text") or "")
                    if not text:
                        continue
                    total += 1
                    safe_text, hits = redact_secrets(text)
                    redacted_total += hits
                    recent.append(MessageTurn(
                        role=role,
                        text=_truncate_text(safe_text, max_chars_per_turn),
                        timestamp=str(obj.get("timestamp") or ""),
                        index=total,
                    ))
        except OSError:
            pass

    return SessionSnapshot(
        runtime=spec.id,
        session_id=session_meta["session_id"],
        title=session_meta["title"],
        workspace=session_meta["workspace"],
        updated_at=session_meta["updated_at"],
        updated_iso=session_meta["updated_iso"],
        message_count=total,
        turns=list(recent),
        artifacts=[],
        redacted_count=redacted_total,
    )


# ---------------------------------------------------------------------------
# 统一多引擎分发读取与跨全网历史检索
# ---------------------------------------------------------------------------

def list_runtime_sessions(
    paths: BridgePaths,
    runtime: str,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    limit: int = 10,
    exclude_session_id: str | None = None,
) -> list[dict[str, Any]]:
    rt = normalize_runtime(runtime)
    if rt == "codex":
        return list_codex_sessions(paths, workspace, linked_workspaces=linked_workspaces, limit=limit, exclude_session_id=exclude_session_id)
    if rt == "antigravity":
        return list_agy_sessions(paths, workspace, linked_workspaces=linked_workspaces, limit=limit, exclude_session_id=exclude_session_id)
    if rt == "claude_code":
        return list_claude_sessions(paths, workspace, linked_workspaces=linked_workspaces, limit=limit, exclude_session_id=exclude_session_id)
    if rt == "deepseek":
        return list_dsh_sessions(paths, workspace, linked_workspaces=linked_workspaces, limit=limit, exclude_session_id=exclude_session_id)
    for spec in load_custom_harness_specs(paths):
        if spec.id == rt:
            return list_custom_jsonl_sessions(spec, workspace, linked_workspaces=linked_workspaces, limit=limit, exclude_session_id=exclude_session_id)
    raise ValueError(f"Unsupported runtime: {runtime!r}")


def read_runtime_session(
    paths: BridgePaths,
    runtime: str,
    session_meta: dict[str, Any],
    *,
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
) -> SessionSnapshot:
    rt = normalize_runtime(runtime)
    if rt == "codex":
        return read_codex_session(paths, session_meta, max_turns=max_turns, max_chars_per_turn=max_chars_per_turn)
    if rt == "antigravity":
        return read_agy_session(paths, session_meta, max_turns=max_turns, max_chars_per_turn=max_chars_per_turn)
    if rt == "claude_code":
        return read_claude_session(paths, session_meta, max_turns=max_turns, max_chars_per_turn=max_chars_per_turn)
    if rt == "deepseek":
        return read_dsh_session(paths, session_meta, max_turns=max_turns, max_chars_per_turn=max_chars_per_turn)
    for spec in load_custom_harness_specs(paths):
        if spec.id == rt:
            return read_custom_jsonl_session(spec, session_meta, max_turns=max_turns, max_chars_per_turn=max_chars_per_turn)
    raise ValueError(f"Unsupported runtime: {runtime!r}")


def latest_session_snapshot(
    paths: BridgePaths,
    runtime: str,
    workspace: Path,
    *,
    linked_workspaces: Iterable[Path] = (),
    max_turns: int = 8,
    max_chars_per_turn: int = 1800,
    exclude_session_id: str | None = None,
) -> SessionSnapshot | None:
    """获取指定运行时在当前项目工作区组下最新活跃的一条会话快照。"""
    rt = normalize_runtime(runtime)
    items = list_runtime_sessions(
        paths,
        rt,
        workspace,
        linked_workspaces=linked_workspaces,
        limit=1,
        exclude_session_id=exclude_session_id,
    )
    if not items:
        return None
    return read_runtime_session(paths, rt, items[0], max_turns=max_turns, max_chars_per_turn=max_chars_per_turn)


def search_sessions(
    paths: BridgePaths,
    workspace: Path,
    query: str,
    *,
    linked_workspaces: Iterable[Path] = (),
    runtime: str = "all",
    limit: int = 8,
) -> list[dict[str, Any]]:
    """按关键词跨全部已接入引擎（或指定引擎）检索同项目组的历史决定。"""
    q = query.strip().casefold()
    if not q:
        return []
    custom_ids = tuple(s.id for s in load_custom_harness_specs(paths))
    all_rts = (*BUILTIN_RUNTIMES, *custom_ids)
    if runtime in ("all", "both"):
        targets = all_rts
    else:
        norm = normalize_runtime(runtime)
        if norm not in all_rts:
            raise ValueError(f"Unsupported runtime filter: {runtime!r}")
        targets = (norm,)

    hits: list[dict[str, Any]] = []
    for rt in targets:
        metas = list_runtime_sessions(paths, rt, workspace, linked_workspaces=linked_workspaces, limit=20)
        for meta in metas:
            title_hit = q in meta["title"].casefold()
            snap = read_runtime_session(paths, rt, meta, max_turns=12, max_chars_per_turn=800)
            matched_snippets: list[str] = []
            for turn in reversed(snap.turns):
                pos = turn.text.casefold().find(q)
                if pos != -1:
                    start = max(0, pos - 90)
                    end = min(len(turn.text), pos + len(q) + 150)
                    matched_snippets.append(f"[{turn.role}] {turn.text[start:end].strip()}")
                    if len(matched_snippets) >= 2:
                        break
            if title_hit or matched_snippets:
                hits.append({
                    "runtime": rt,
                    "session_id": meta["session_id"],
                    "title": meta["title"],
                    "workspace": meta["workspace"],
                    "updated_at": meta["updated_at"],
                    "updated_iso": meta["updated_iso"],
                    "snippets": matched_snippets,
                })
    hits.sort(key=lambda h: h["updated_at"], reverse=True)
    return hits[:limit]
