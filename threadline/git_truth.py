"""磁盘客观真相校准器与零拷贝隔离 Git Worktree 管理。

核心价值：
1. 任何跨端对齐、审计或优化，都不只信“旧聊天记录里说了什么”，而是用磁盘真实文件状态（Git status / diff / 文件 mtime）
   与对面最后活跃时间戳交叉比对，精准识别会话结束后新发生的改动，杜绝陈旧上下文误导；
2. 复用并提纯 v1 的零拷贝隔离 Git Worktree 能力，支持按需让对面在独立工作树中试改并输出可复验 SHA-256 变更清单。
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Any, Iterable

from .config import redact_secrets


_SAFE_GIT_REF_RE = re.compile(r"^[A-Za-z0-9._/@^{}~]+(?:-[A-Za-z0-9._/@^{}~]+)*$")
_IGNORED_DIR_NAMES = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv", ".next", "dist", "build", ".cache", ".pytest_cache",
})


def _git(repo: Path, *args: str, check: bool = False, timeout: int = 20) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        check=check,
        timeout=timeout,
    )


def find_git_root(path: Path) -> Path | None:
    """定位给定路径所属的 Git 仓库根目录（若非 Git 目录则返回 None）。"""
    target = path if path.is_dir() else path.parent
    try:
        res = _git(target, "rev-parse", "--show-toplevel")
        if res.returncode == 0:
            root = Path(res.stdout.decode("utf-8", errors="replace").strip()).resolve()
            if root.is_dir():
                return root
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def git_head_sha(repo: Path) -> str:
    res = _git(repo, "rev-parse", "HEAD", check=True)
    return res.stdout.decode("ascii").strip()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")


def _scan_recent_files(
    root: Path,
    *,
    since_ts: float = 0.0,
    max_files: int = 30,
    max_depth: int = 4,
) -> list[dict[str, Any]]:
    """扫描目录下最近修改的普通文件（用于非 Git 目录或与会话时间戳对比漂移）。"""
    items: list[tuple[float, str, int]] = []
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        depth = len(current.parts) - base_depth
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIR_NAMES and not d.startswith(".")]
        if depth >= max_depth:
            dirnames[:] = []
        for fname in filenames:
            if fname.startswith(".") or fname.endswith(".pyc"):
                continue
            full = current / fname
            try:
                st = full.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if since_ts and st.st_mtime <= since_ts:
                continue
            rel = str(full.relative_to(root))
            items.append((st.st_mtime, rel, st.st_size))
    items.sort(key=lambda x: x[0], reverse=True)
    return [
        {"path": rel, "mtime": ts, "mtime_iso": _iso(ts), "bytes": size}
        for ts, rel, size in items[:max_files]
    ]


def collect_disk_truth(
    workspace: Path,
    *,
    reference_ts: float = 0.0,
    extra_read_paths: Iterable[Path] = (),
    max_diff_chars: int = 6000,
) -> dict[str, Any]:
    """采集当前工作区（及附加只读路径）的客观磁盘状态，并与参考时间戳比对是否发生会话后改动。"""
    git_root = find_git_root(workspace)
    truth: dict[str, Any] = {
        "workspace": str(workspace),
        "is_git_repo": git_root is not None,
        "git_root": str(git_root) if git_root else None,
        "branch": None,
        "head_sha": None,
        "dirty_files": [],
        "diff_stat": "",
        "diff_excerpt": "",
        "modified_after_reference": [],
        "recent_files": [],
        "extra_targets": [],
    }

    if git_root is not None:
        br = _git(git_root, "rev-parse", "--abbrev-ref", "HEAD")
        if br.returncode == 0:
            truth["branch"] = br.stdout.decode("utf-8", errors="replace").strip()
        hd = _git(git_root, "rev-parse", "--short", "HEAD")
        if hd.returncode == 0:
            truth["head_sha"] = hd.stdout.decode("utf-8", errors="replace").strip()

        st = _git(git_root, "status", "--porcelain=v1", "-z", "-uall")
        if st.returncode == 0:
            dirty: list[dict[str, Any]] = []
            # -z 保留中文、换行和首尾空格。重命名和复制的目标路径在前，旧路径单独占一项。
            entries = iter(st.stdout.split(b"\0"))
            for entry_data in entries:
                if len(entry_data) < 4:
                    continue
                code = entry_data[:2].decode("ascii")
                rel = os.fsdecode(entry_data[3:])
                if "R" in code or "C" in code:
                    next(entries, None)
                full = git_root / rel
                mtime = 0.0
                if full.is_file():
                    try:
                        mtime = full.stat().st_mtime
                    except OSError:
                        mtime = 0.0
                entry = {
                    "status": code.strip() or code,
                    "path": rel,
                    "mtime": mtime,
                    "mtime_iso": _iso(mtime) if mtime else "",
                }
                dirty.append(entry)
                if reference_ts and mtime > reference_ts + 1.0:
                    truth["modified_after_reference"].append(entry)
            truth["dirty_files"] = dirty[:60]

        dstat = _git(git_root, "diff", "--stat", "HEAD")
        if dstat.returncode == 0:
            truth["diff_stat"] = dstat.stdout.decode("utf-8", errors="replace").strip()[:2000]

        diff_res = _git(git_root, "diff", "-U2", "HEAD")
        if diff_res.returncode == 0:
            raw_diff = diff_res.stdout.decode("utf-8", errors="replace").strip()
            if raw_diff:
                safe_diff, _ = redact_secrets(raw_diff)
                if len(safe_diff) > max_diff_chars:
                    safe_diff = safe_diff[:max_diff_chars] + f"\n...[diff 已截断，共 {len(raw_diff)} 字符]..."
                truth["diff_excerpt"] = safe_diff

    # 无论是否 Git 仓库，补充扫描近期文件变化（尤其覆盖非 Git 业务目录如「艺术/lab/v2」）
    scan_target = workspace
    truth["recent_files"] = _scan_recent_files(scan_target, max_files=15)
    if reference_ts and not truth["modified_after_reference"]:
        truth["modified_after_reference"] = _scan_recent_files(scan_target, since_ts=reference_ts + 1.0, max_files=20)

    # 采集附加只读路径的元信息（如简历 PDF/PNG 或关联目录最近改动）
    for ep in extra_read_paths:
        if ep.is_file():
            st_info = ep.stat()
            item: dict[str, Any] = {
                "path": str(ep),
                "kind": "file",
                "bytes": st_info.st_size,
                "mtime_iso": _iso(st_info.st_mtime),
            }
            if reference_ts and st_info.st_mtime > reference_ts + 1.0:
                item["modified_after_reference"] = True
            truth["extra_targets"].append(item)
        elif ep.is_dir():
            truth["extra_targets"].append({
                "path": str(ep),
                "kind": "dir",
                "recent_files": _scan_recent_files(ep, max_files=10),
            })

    return truth


# ---------------------------------------------------------------------------
# 隔离 Git Worktree 管理（供 peer_try_in_worktree 按需试改使用）
# ---------------------------------------------------------------------------

def create_isolated_worktree(repo: Path, dest: Path, *, ref: str = "HEAD") -> tuple[Path, str]:
    """零拷贝拉出 detach 隔离 Git Worktree，绝不污染用户主目录当前分支。"""
    repo_root = find_git_root(repo)
    if repo_root is None:
        raise ValueError(f"目录不是有效的 Git 仓库，无法创建隔离 worktree：{repo}")
    if not isinstance(ref, str) or not ref or ref.startswith("-") or not _SAFE_GIT_REF_RE.fullmatch(ref):
        raise ValueError(f"无效的 Git 引用：{ref}")
    dest_path = dest.expanduser().resolve()
    if dest_path.exists():
        raise ValueError(f"目标隔离 worktree 已存在：{dest_path}")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    base_sha = git_head_sha(repo_root)
    res = _git(repo_root, "worktree", "add", "--detach", str(dest_path), ref, timeout=30)
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip()[:240]
        raise RuntimeError(f"创建隔离 worktree 失败：{detail}")
    return dest_path, base_sha


def remove_isolated_worktree(repo: Path, dest: Path) -> None:
    repo_root = find_git_root(repo)
    if repo_root is None:
        return
    try:
        _git(repo_root, "worktree", "remove", "--force", str(dest.resolve()), timeout=20)
        _git(repo_root, "worktree", "prune", timeout=15)
    except (OSError, subprocess.SubprocessError):
        pass


def compute_worktree_changeset(
    worktree: Path,
    *,
    base_sha: str,
    max_changed_files: int = 300,
    max_file_bytes: int = 16 * 1024 * 1024,
) -> dict[str, Any]:
    """计算隔离 worktree 相对 base_sha 的完整变更集、SHA-256 指纹与可读 diff 摘要。"""
    root = worktree.resolve(strict=True)
    changed: list[str] = []

    diff_names = _git(root, "diff", "--name-status", "-z", "--no-renames", base_sha)
    if diff_names.returncode != 0:
        raise RuntimeError("无法相对基线提交计算 worktree 变更集")
    tokens = diff_names.stdout.split(b"\0")
    i = 0
    while i + 1 < len(tokens):
        status_tok, path_tok = tokens[i], tokens[i + 1]
        i += 2
        if status_tok and path_tok:
            rel = path_tok.decode("utf-8", errors="strict")
            if rel:
                changed.append(rel)

    untracked = _git(root, "ls-files", "--others", "-z").stdout.split(b"\0")
    for raw in untracked:
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="strict")
        if rel.startswith(".git/") or rel == ".git" or "__pycache__" in Path(rel).parts or rel.endswith(".pyc"):
            continue
        changed.append(rel)

    unique = sorted(set(changed))
    if len(unique) > max_changed_files:
        raise RuntimeError(f"单次试改文件数超出上限（{len(unique)} > {max_changed_files}）")

    files: dict[str, str] = {}
    deleted: list[str] = []
    pairs: list[tuple[str, str]] = []
    for rel in unique:
        rel_p = Path(rel)
        if rel_p.is_absolute() or ".." in rel_p.parts:
            raise RuntimeError(f"检测到越界变更路径：{rel}")
        cursor = root
        for part in rel_p.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise RuntimeError(f"工作区变更包含不支持的符号链接：{rel}")
        if not cursor.exists():
            deleted.append(rel)
            pairs.append((rel, "DELETED"))
            continue
        st_mode = cursor.lstat().st_mode
        if not stat.S_ISREG(st_mode):
            raise RuntimeError(f"不支持的非普通文件变更：{rel}")
        resolved = cursor.resolve(strict=True)
        resolved.relative_to(root)
        if resolved.stat().st_size > max_file_bytes:
            raise RuntimeError(f"单文件超出体积上限：{rel}")
        sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
        files[rel] = sha
        pairs.append((rel, sha))

    digest = hashlib.sha256(
        json.dumps({"base_sha": base_sha, "changes": pairs}, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    patch_res = _git(root, "diff", "-U3", base_sha)
    raw_patch = patch_res.stdout.decode("utf-8", errors="replace") if patch_res.returncode == 0 else ""
    safe_patch, _ = redact_secrets(raw_patch)

    return {
        "worktree": str(root),
        "base_sha": base_sha,
        "digest": digest,
        "modified_or_added": sorted(files.keys()),
        "deleted": deleted,
        "file_hashes": files,
        "diff_excerpt": safe_patch[:8000] + ("\n...[patch 已截断]..." if len(safe_patch) > 8000 else ""),
    }
