"""SDK 和侦察复用的本机只读范围。"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import stat

from superagent.local_references import (
    _blocked_component,
    _is_blocked_path,
    _open_path,
    _read_text_preview,
)

_EXTRA_SENSITIVE_NAMES = frozenset({
    'private.json', 'settings.json', 'config.local.json', 'master.key', 'secrets.env',
})


def is_sensitive_component(name: str) -> bool:
    return _blocked_component(name) or name.casefold() in _EXTRA_SENSITIVE_NAMES


def checked_path(raw_path: str | Path, *, allow_missing: bool = False) -> Path | None:
    """拒绝敏感路径、符号链接和不安全的文件类型。"""
    try:
        path = Path(raw_path)
        if not path.is_absolute() or '..' in path.parts or path == Path(path.anchor):
            return None
        if any(is_sensitive_component(part) for part in path.parts[1:]):
            return None
        if _is_blocked_path(path, Path(path.anchor), Path.home()):
            return None
        resolved = path.resolve(strict=not allow_missing)
        # macOS 临时目录的系统别名会出现在 tempfile 及 SDK 参数里。
        canonical = path
        if os.uname().sysname == 'Darwin' and (
            path.is_relative_to('/tmp') or path.is_relative_to('/var/folders')
        ):
            canonical = Path('/private') / path.relative_to('/')
        if resolved != canonical:
            return None
        # resolve() 无法发现指向自身所在目录等无效链接。
        for parent in (canonical, *canonical.parents):
            if parent.is_symlink():
                return None
        try:
            info = resolved.stat()
        except FileNotFoundError:
            return resolved if allow_missing else None
        if stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
            return resolved
    except (OSError, RuntimeError, TypeError, ValueError):
        pass
    return None


@contextmanager
def open_checked_descriptor(path: Path, *, directory: bool = False):
    """从根目录逐级打开已校验的绝对路径，不跟随符号链接。"""
    with ExitStack() as opened:
        fd = opened.enter_context(_open_path(path.anchor, directory=True))
        for index, name in enumerate(path.parts[1:], 2):
            fd = opened.enter_context(
                _open_path(name, parent_fd=fd, directory=directory or index < len(path.parts))
            )
        yield fd


def safe_text_preview(path: Path, limit: int) -> str | None:
    checked = checked_path(path)
    if checked is None:
        return None
    try:
        with open_checked_descriptor(checked) as fd:
            preview, _ = _read_text_preview(fd, limit)
            return preview['excerpt'] if preview else None
    except OSError:
        return None
