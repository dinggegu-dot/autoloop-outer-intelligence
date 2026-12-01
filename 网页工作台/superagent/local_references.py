"""本机只读参考文件/目录检查与快捷模板校验。原件留在本机，绝不复制或修改。"""
from contextlib import ExitStack, contextmanager
import errno
import hashlib
from itertools import islice
import os
from pathlib import Path
import re
import stat

from workbench import Problem

MAX_FILES = 12
MAX_FILE_BYTES = 32_768
MAX_EXCERPT_CHARS = 1_800
MAX_TOTAL_EXCERPT_CHARS = 4_500
MAX_SCAN_ENTRIES = 400
MAX_TEMPLATES = 24

_BLOCKED_DIRS = frozenset((
    '.git', '.hg', '.svn', '.ssh', '.aws', '.gnupg', '.codex', '.gemini', '.agents',
    '.agent-autoloop', 'node_modules', '__pycache__', '.venv', 'venv', 'keychains',
))
_BLOCKED_NAMES = frozenset((
    '.env', 'id_rsa', 'id_ed25519', 'id_ecdsa', 'known_hosts', 'authorized_keys',
    'credentials.json', 'secrets.json', 'gateway.key',
))
_BLOCKED_SUFFIXES = frozenset((
    '.pem', '.key', '.p12', '.pfx', '.jks', '.keystore', '.sqlite', '.sqlite3', '.db',
    '.pyc', '.pyo', '.so', '.dylib', '.dll', '.exe', '.zip', '.tar', '.gz', '.7z',
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf', '.mp4', '.mov', '.mp3', '.wav',
))
_SENSITIVE_PATTERNS = (
    re.compile(r'^\.env(\..+)?$', re.I),
    re.compile(r'(secret|credential|private[_-]?key|token)', re.I),
    re.compile(r'\.(?:sqlite3?|db)-(?:wal|shm|journal)$', re.I),
)
_SECRET_TEXT = re.compile(
    rb'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----'
    rb'|\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}'
    rb'|sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}|xox[baprs]-[A-Za-z0-9-]{20,}'
    rb'|(?:AKIA|ASIA)[A-Z0-9]{16})(?![A-Za-z0-9])'
)


def _is_sensitive_name(name):
    lower = name.lower()
    if lower in _BLOCKED_NAMES:
        return True
    suffix = Path(lower).suffix
    if suffix in _BLOCKED_SUFFIXES:
        return True
    return any(pattern.search(name) for pattern in _SENSITIVE_PATTERNS)


def _blocked_component(name):
    return name.startswith('.') or name.casefold() in _BLOCKED_DIRS or _is_sensitive_name(name)


def _is_blocked_path(path, root, home):
    if any(_blocked_component(name) for name in path.relative_to(root).parts):
        return True
    protected = (*map(str.casefold, home.parts), 'library', 'application support', 'autoloop')
    return tuple(map(str.casefold, path.parts[:len(protected)])) == protected


@contextmanager
def _open_path(path, *, parent_fd=None, directory=False):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if directory:
        flags |= os.O_DIRECTORY
    fd = os.open(path, flags, dir_fd=parent_fd)
    try:
        yield fd
    finally:
        os.close(fd)


def _read_text_preview(fd, excerpt_limit):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None, '只接受没有其他硬链接的普通文件'
    oversized = '文件超过 32 KB 上限，已跳过'
    if info.st_size > MAX_FILE_BYTES:
        return None, oversized
    with os.fdopen(os.dup(fd), 'rb') as source:
        data = source.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        return None, oversized
    if b'\x00' in data:
        return None, '二进制文件已跳过'
    if _SECRET_TEXT.search(data):
        return None, '文件包含凭据格式的内容，已跳过'
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        return None, '非 UTF-8 文本已跳过'
    truncated = len(text) > excerpt_limit
    excerpt = (text[:excerpt_limit - 1] + '…' if excerpt_limit else '') if truncated else text
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'excerpt': excerpt, 'truncated': truncated}, None


def _scan_directory(fd, directory, root, home, limit):
    files, skipped = [], []
    remaining_entries = MAX_SCAN_ENTRIES
    remaining_excerpt = MAX_TOTAL_EXCERPT_CHARS
    limited = False

    def skip(name, reason):
        if len(skipped) < 23:
            skipped.append({'name': name, 'reason': reason})

    def walk(parent_fd, relative=Path()):
        nonlocal remaining_entries, remaining_excerpt, limited
        with os.scandir(parent_fd) as entries:
            bounded = list(islice(entries, remaining_entries + 1))
        if len(bounded) > remaining_entries:
            limited = True
            bounded.pop()
        remaining_entries -= len(bounded)
        for entry in sorted(bounded, key=lambda item: item.name):
            child = relative / entry.name
            name = str(child)
            try:
                if entry.is_symlink() or _is_blocked_path(directory / child, root, home):
                    skip(name, '隐藏路径、符号链接或敏感路径已跳过')
                elif entry.is_dir(follow_symlinks=False):
                    if not remaining_entries:
                        limited = True
                        continue
                    with _open_path(entry.name, parent_fd=parent_fd, directory=True) as child_fd:
                        walk(child_fd, child)
                elif len(files) >= limit:
                    skip(name, f'单次最多选择 {limit} 个参考文件')
                elif entry.is_file(follow_symlinks=False):
                    with _open_path(entry.name, parent_fd=parent_fd) as file_fd:
                        info, reason = _read_text_preview(file_fd, min(MAX_EXCERPT_CHARS, remaining_excerpt))
                    if info:
                        files.append({'name': name, **info})
                        remaining_excerpt -= len(info['excerpt'])
                    else:
                        skip(name, reason)
                else:
                    skip(name, '只接受普通文件')
            except OSError:
                skip(name, '条目不可读，已跳过')

    walk(fd)
    if limited:
        skipped.append({'name': '…', 'reason': f'目录条目超过 {MAX_SCAN_ENTRIES} 个，已停止继续扫描'})
    return files, skipped


def inspect_local_path(raw_path, *, max_files=MAX_FILES, home=None, extra_roots=()):
    """只读列出本机指定文件或目录下的安全文本参考清单，原件不复制不修改。"""
    if not isinstance(raw_path, str) or not raw_path.strip() or len(raw_path) > 1000 or '\x00' in raw_path:
        raise Problem('请填写有效的本机文件或目录绝对路径')
    if type(max_files) is not int or not 1 <= max_files <= MAX_FILES:
        raise Problem(f'参考文件数量上限须在 1 至 {MAX_FILES} 之间')
    base_home = Path(home).resolve() if home is not None else Path.home().resolve()
    try:
        candidate = Path(raw_path.strip()).expanduser()
    except RuntimeError:
        raise Problem('请使用当前用户的本机绝对路径') from None
    if not candidate.is_absolute() or '..' in candidate.parts:
        raise Problem('请使用本机绝对路径（例如 ~/Documents/...）')
    roots = (base_home, *(Path(root).resolve() for root in extra_roots if root))
    root = next((root for root in roots if candidate.is_relative_to(root)), None)
    if root is None:
        raise Problem('只允许读取当前用户主目录或工作区内的本地文件', 403)
    if _is_blocked_path(candidate, root, base_home):
        raise Problem('该路径属于系统凭据或运行配置目录，禁止共享给模型', 403)
    try:
        with ExitStack() as opened:
            fd = opened.enter_context(_open_path(root, directory=True))
            parts = candidate.relative_to(root).parts
            for index, name in enumerate(parts):
                fd = opened.enter_context(_open_path(name, parent_fd=fd, directory=index < len(parts) - 1))
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                files, skipped = _scan_directory(fd, candidate, root, base_home, max_files)
                kind = 'dir'
            else:
                info, reason = _read_text_preview(fd, MAX_EXCERPT_CHARS)
                if not info:
                    raise Problem(reason)
                files, skipped, kind = [{'name': candidate.name, **info}], [], 'file'
    except FileNotFoundError:
        raise Problem('所选本机路径不存在', 404) from None
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Problem('只接受普通文件或目录路径，拒绝符号链接', 403) from None
        raise Problem('无法读取所选本机路径', 403) from None
    return {'root_label': candidate.name or str(candidate), 'kind': kind, 'read_only': True,
            'files': files, 'skipped': skipped}


def validate_templates(raw):
    """校验本机保存的工单快捷模板列表。"""
    if type(raw) is not list or len(raw) > MAX_TEMPLATES:
        raise Problem(f'工单模板数量不能超过 {MAX_TEMPLATES} 个')
    cleaned = []
    seen = set()
    for item in raw:
        if type(item) is not dict:
            raise Problem('模板格式无效')
        allowed = {'id', 'name', 'category', 'goal', 'acceptance', 'team_review_mode'}
        if not {'id', 'name', 'goal'} <= item.keys() <= allowed:
            raise Problem('模板字段超出允许范围')
        tid = item.get('id')
        name = item.get('name')
        goal = item.get('goal')
        category = item.get('category', '自定义')
        acceptance = item.get('acceptance', '')
        mode = item.get('team_review_mode', '')
        if (not isinstance(tid, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,48}', tid) or tid in seen
                or not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or '\x00' in name
                or not isinstance(category, str) or len(category.strip()) > 24 or '\x00' in category
                or not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 4000 or '\x00' in goal
                or not isinstance(acceptance, str) or len(acceptance.strip()) > 3000 or '\x00' in acceptance
                or mode not in ('', 'review', 'review_and_decide')):
            raise Problem('模板内容格式或长度无效')
        try:
            for text in (name, category, goal, acceptance):
                text.encode('utf-8')
        except UnicodeError:
            raise Problem('模板内容格式或长度无效') from None
        seen.add(tid)
        cleaned.append({
            'id': tid,
            'name': name.strip(),
            'category': category.strip() or '自定义',
            'goal': goal.strip(),
            'acceptance': acceptance.strip(),
            'team_review_mode': mode,
        })
    return cleaned
