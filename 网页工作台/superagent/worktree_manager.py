"""大仓库隔离 Git Worktree 管理与变更集指纹清单（突破 200 文件全量拷贝瓶颈）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import stat
import subprocess
from typing import Iterable

from workbench import Problem


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ['git', *args],
        cwd=str(repo),
        capture_output=True,
        check=check,
        timeout=30,
    )


def is_git_repo(path: Path | str) -> bool:
    root = Path(path)
    if not root.is_dir():
        return False
    if not (root / '.git').exists():
        return False
    try:
        res = _git(root, 'rev-parse', '--is-inside-work-tree', check=False)
        return res.returncode == 0 and res.stdout.strip() == b'true'
    except (OSError, subprocess.SubprocessError):
        return False


def git_head_sha(repo: Path | str) -> str:
    res = _git(Path(repo), 'rev-parse', 'HEAD')
    return res.stdout.decode('ascii').strip()


def create_isolated_worktree(repo: Path | str, dest: Path | str, *, ref: str = 'HEAD') -> Path:
    """为单张工单或单个并行工作包零拷贝拉出独立 Git worktree（自动 detach，不污染主分支）。"""
    repo_path = Path(repo).resolve(strict=True)
    dest_path = Path(dest).resolve()
    if dest_path.exists():
        raise Problem('目标隔离 worktree 目录已存在')
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _git(repo_path, 'worktree', 'add', '--detach', str(dest_path), ref)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode('utf-8', errors='replace').strip()[:200]
        raise Problem(f'创建隔离 worktree 失败：{detail}') from None
    return dest_path


def remove_isolated_worktree(repo: Path | str, dest: Path | str) -> None:
    repo_path = Path(repo).resolve()
    dest_path = Path(dest).resolve()
    try:
        _git(repo_path, 'worktree', 'remove', '--force', str(dest_path), check=False)
        _git(repo_path, 'worktree', 'prune', check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _normalize_prefix(raw: str) -> str:
    cleaned = str(raw or '').strip().lstrip('./').rstrip('/')
    if not cleaned or '..' in Path(cleaned).parts:
        raise ValueError(f'无效写域路径前缀：{raw}')
    return cleaned


def _within_prefixes(rel_path: str, prefixes: tuple[str, ...]) -> bool:
    for prefix in prefixes:
        if rel_path == prefix or rel_path.startswith(prefix + '/'):
            return True
    return False


def _digest_pairs(base_sha: str, items: list[tuple[str, str]]) -> str:
    encoded = json.dumps({'base_sha': base_sha, 'changes': items}, ensure_ascii=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def git_changeset_manifest(
    worktree: Path | str,
    *,
    base_sha: str | None = None,
    allowed_write_prefixes: Iterable[str] | None = None,
    max_changed_files: int = 500,
    max_file_bytes: int = 16 * 1024 * 1024,
) -> dict:
    """对任意规模的 Git 仓库按变更集计算可复验摘要，并校验并行工作包写域互斥边界。"""
    root = Path(worktree).resolve(strict=True)
    if not is_git_repo(root):
        raise Problem('目标目录不是有效的 Git 工作区')
    resolved_base = base_sha or git_head_sha(root)
    prefixes = tuple(_normalize_prefix(p) for p in allowed_write_prefixes) if allowed_write_prefixes is not None else None

    status = _git(root, 'status', '--porcelain=v1', '-z', '-uall').stdout
    changed_paths: list[str] = []
    tokens = status.split(b'\0')
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if not entry or len(entry) < 4:
            continue
        code = entry[:2].decode('ascii', errors='ignore')
        path_bytes = entry[3:]
        rel = path_bytes.decode('utf-8', errors='strict')
        if code[0] in ('R', 'C') or code[1] in ('R', 'C'):
            # porcelain -z 重命名/拷贝后紧跟原始路径，需要同时纳入写域校验并跳过
            if idx < len(tokens):
                orig = tokens[idx].decode('utf-8', errors='strict')
                idx += 1
                if orig:
                    changed_paths.append(orig)
        changed_paths.append(rel)

    unique_paths = sorted(set(changed_paths))
    if len(unique_paths) > max_changed_files:
        raise Problem(f'单次变更文件数超出安全上限（{len(unique_paths)} > {max_changed_files}）')

    files: dict[str, str] = {}
    deleted: list[str] = []
    pairs: list[tuple[str, str]] = []
    for rel in unique_paths:
        if Path(rel).name == 'AGENTS.md':
            continue
        if prefixes is not None and not _within_prefixes(rel, prefixes):
            raise Problem(f'变更文件越出工作包授权写域：{rel}')
        full = root / rel
        if not full.exists() and not full.is_symlink():
            deleted.append(rel)
            pairs.append((rel, 'DELETED'))
            continue
        mode = full.lstat().st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
            raise Problem(f'工作区变更包含不支持的文件类型：{rel}')
        size = full.stat().st_size
        if size > max_file_bytes:
            raise Problem(f'变更文件超出单文件大小上限：{rel}')
        file_sha = hashlib.sha256(full.read_bytes()).hexdigest()
        files[rel] = file_sha
        pairs.append((rel, file_sha))

    return {
        'mode': 'git_worktree',
        'base_sha': resolved_base,
        'digest': _digest_pairs(resolved_base, pairs),
        'artifacts': sorted(files.keys()),
        'files': files,
        'deleted': deleted,
    }
