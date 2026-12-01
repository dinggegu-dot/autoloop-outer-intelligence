"""本机只读参考文件/目录检查与快捷模板校验。原件留在本机，绝不复制或修改。"""
import hashlib
import os
from pathlib import Path
import re

from workbench import Problem

MAX_FILES = 12
MAX_FILE_BYTES = 32_768
MAX_EXCERPT_CHARS = 1_800
MAX_TOTAL_EXCERPT_CHARS = 4_500
MAX_SCAN_ENTRIES = 400
MAX_TEMPLATES = 24

_BLOCKED_DIRS = frozenset((
    '.git', '.hg', '.svn', '.ssh', '.aws', '.gnupg', '.codex', '.gemini', '.agents',
    '.agent-autoloop', 'node_modules', '__pycache__', '.venv', 'venv', 'Keychains',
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
)


def _is_sensitive_name(name):
    lower = name.lower()
    if lower in _BLOCKED_NAMES:
        return True
    suffix = Path(lower).suffix
    if suffix in _BLOCKED_SUFFIXES:
        return True
    return any(pattern.search(name) for pattern in _SENSITIVE_PATTERNS)


def _is_blocked_path(path, home):
    resolved = path.resolve()
    parts = set(resolved.parts)
    if parts & _BLOCKED_DIRS:
        return True
    sensitive_roots = (
        home / 'Library' / 'Keychains',
        home / 'Library' / 'Application Support' / 'Autoloop',
        home / '.ssh',
        home / '.aws',
        home / '.gnupg',
        home / '.codex',
        home / '.gemini',
    )
    return any(resolved == root or root in resolved.parents for root in sensitive_roots)


def _allowed_root(path, home, extra_roots=()):
    resolved = path.resolve()
    roots = [home.resolve(), *(Path(root).resolve() for root in extra_roots if root)]
    return any(resolved == root or root in resolved.parents for root in roots)


def _read_text_preview(file_path):
    size = file_path.stat().st_size
    if size > MAX_FILE_BYTES:
        return None, size, '文件超过 32 KB 上限，已跳过'
    data = file_path.read_bytes()
    if b'\x00' in data:
        return None, size, '二进制文件已跳过'
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        return None, size, '非 UTF-8 文本已跳过'
    digest = hashlib.sha256(data).hexdigest()
    truncated = len(text) > MAX_EXCERPT_CHARS
    excerpt = text[:MAX_EXCERPT_CHARS] + ('…' if truncated else '')
    return {'bytes': size, 'sha256': digest, 'excerpt': excerpt, 'truncated': truncated}, size, None


def inspect_local_path(raw_path, *, max_files=MAX_FILES, home=None, extra_roots=()):
    """只读列出本机指定文件或目录下的安全文本参考清单，原件不复制不修改。"""
    if not isinstance(raw_path, str) or not raw_path.strip() or len(raw_path) > 1000 or '\x00' in raw_path:
        raise Problem('请填写有效的本机文件或目录绝对路径')
    limit = max(1, min(MAX_FILES, int(max_files))) if type(max_files) is int else MAX_FILES
    base_home = Path(home).resolve() if home is not None else Path.home().resolve()
    candidate = Path(raw_path.strip()).expanduser()
    if not candidate.is_absolute():
        raise Problem('请使用本机绝对路径（例如 ~/Documents/...）')
    if candidate.is_symlink():
        raise Problem('出于安全边界，不支持通过符号链接读取本机参考')
    if not candidate.exists():
        raise Problem('所选本机路径不存在', 404)
    if not _allowed_root(candidate, base_home, extra_roots=extra_roots):
        raise Problem('只允许读取当前用户主目录或工作区内的本地文件', 403)
    if _is_blocked_path(candidate, base_home):
        raise Problem('该路径属于系统凭据或运行配置目录，禁止共享给模型', 403)

    resolved = candidate.resolve()
    files = []
    skipped = []
    if resolved.is_file():
        if _is_sensitive_name(resolved.name):
            raise Problem('该文件属于凭据或二进制类型，禁止共享给模型', 403)
        info, _size, reason = _read_text_preview(resolved)
        if info is None:
            raise Problem(reason or '无法读取该文件')
        files.append({'name': resolved.name, **info})
        return {
            'root_label': resolved.name,
            'kind': 'file',
            'read_only': True,
            'files': files,
            'skipped': skipped,
        }

    if not resolved.is_dir():
        raise Problem('仅支持普通文件或目录')

    scanned = 0
    for dirpath, dirnames, filenames in os.walk(resolved, followlinks=False):
        current_dir = Path(dirpath)
        kept_dirs = []
        for dname in sorted(dirnames):
            child = current_dir / dname
            if child.is_symlink() or dname.startswith('.') or dname in _BLOCKED_DIRS:
                skipped.append({'name': str(child.relative_to(resolved)) + '/', 'reason': '隐藏目录、符号链接或敏感目录已跳过'})
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            scanned += 1
            if scanned > MAX_SCAN_ENTRIES:
                skipped.append({'name': '…', 'reason': f'目录条目超过 {MAX_SCAN_ENTRIES} 个，已停止继续扫描'})
                break
            fpath = current_dir / fname
            rel = str(fpath.relative_to(resolved))
            if fpath.is_symlink():
                skipped.append({'name': rel, 'reason': '符号链接已跳过'})
                continue
            if fname.startswith('.') or _is_sensitive_name(fname):
                skipped.append({'name': rel, 'reason': '隐私、凭据或二进制文件已自动跳过'})
                continue
            if len(files) >= limit:
                skipped.append({'name': rel, 'reason': f'单次最多选择 {limit} 个参考文件'})
                continue
            try:
                info, _size, reason = _read_text_preview(fpath)
            except OSError:
                skipped.append({'name': rel, 'reason': '文件不可读，已跳过'})
                continue
            if info is None:
                skipped.append({'name': rel, 'reason': reason})
                continue
            files.append({'name': rel, **info})
        if scanned > MAX_SCAN_ENTRIES:
            break

    return {
        'root_label': resolved.name or str(resolved),
        'kind': 'dir',
        'read_only': True,
        'files': files,
        'skipped': skipped[:24],
    }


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
