// 本机只读参考文件/目录投放组件：原件留在本机，只向模型共享用户显式勾选的文本只读摘录。
// 严格过滤隐私、凭据、二进制和超大文件，任何增删都回调 onChange 以重置发送授权。

import { outerCommandUrl } from './config.js';
import { button, el } from './dom_helpers.js';

export const MAX_LOCAL_REF_FILES = 12;
export const MAX_LOCAL_REF_FILE_BYTES = 32768;
export const MAX_LOCAL_REF_EXCERPT_CHARS = 1200;
export const MAX_LOCAL_REF_TOTAL_CHARS = 3200;

const BLOCKED_DIR_SEGMENTS = new Set([
  '.git', '.hg', '.svn', '.ssh', '.aws', '.gnupg', '.codex', '.gemini', '.agents',
  '.agent-autoloop', 'node_modules', '__pycache__', '.venv', 'venv', 'Keychains',
]);
const BLOCKED_FILENAMES = new Set([
  '.env', 'id_rsa', 'id_ed25519', 'id_ecdsa', 'known_hosts', 'authorized_keys',
  'credentials.json', 'secrets.json', 'gateway.key',
]);
const BLOCKED_EXT_RE = /\.(pem|key|p12|pfx|jks|keystore|sqlite|sqlite3|db|pyc|pyo|so|dylib|dll|exe|zip|tar|gz|7z|png|jpg|jpeg|gif|webp|pdf|mp4|mov|mp3|wav)$/i;
const SENSITIVE_NAME_RE = /(^\.env(\..+)?$|secret|credential|private[_-]?key|token)/i;

export function isSensitiveLocalName(relativePath) {
  const parts = String(relativePath || '').replace(/\\/g, '/').split('/').filter(Boolean);
  if (!parts.length) return true;
  for (let i = 0; i < parts.length - 1; i += 1) {
    if (parts[i].startsWith('.') || BLOCKED_DIR_SEGMENTS.has(parts[i])) return true;
  }
  const base = parts[parts.length - 1];
  if (base.startsWith('.') || BLOCKED_FILENAMES.has(base.toLowerCase())) return true;
  if (BLOCKED_EXT_RE.test(base) || SENSITIVE_NAME_RE.test(base)) return true;
  return false;
}

export function formatBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  return `${(n / 1024).toFixed(1)} KB`;
}

export function formatLocalRefsBlock(files, { maxTotalChars = MAX_LOCAL_REF_TOTAL_CHARS } = {}) {
  const checked = (files || []).filter(item => item && item.selected !== false && item.name);
  if (!checked.length) return '';
  const lines = ['【本机只读参考清单（原件留在本机，本次仅共享以下只读摘录）】'];
  for (const item of checked) {
    lines.push(`- ${item.name}（${formatBytes(item.bytes)}，只读）`);
  }
  let used = lines.join('\n').length;
  for (const item of checked) {
    const excerpt = String(item.excerpt || '').trim();
    if (!excerpt) continue;
    const header = `\n--- 参考文件：${item.name} ---\n`;
    const budget = maxTotalChars - used - header.length - 16;
    if (budget <= 40) {
      lines.push(`\n（其余 ${item.name} 摘录已按字符上限省略）`);
      break;
    }
    const snippet = excerpt.length > budget ? excerpt.slice(0, budget) + '…' : excerpt;
    lines.push(header + snippet);
    used += header.length + snippet.length;
  }
  return lines.join('\n');
}

export function mountLocalRefPicker({
  container,
  request = null,
  config = null,
  onChange = () => {},
  allowPathInput = true,
  idPrefix = 'local-ref',
} = {}) {
  if (!container) return null;

  let items = [];
  let skipped = [];

  const box = el('div', null, 'goal-local-refs');
  const head = el('div', null, 'goal-local-refs-head');
  head.append(el('span', '本机参考文件 / 目录（原件留本机 · 只读）', 'goal-local-refs-title'));

  const actions = el('div', null, 'goal-local-refs-actions');
  const fileInput = el('input');
  fileInput.type = 'file';
  fileInput.multiple = true;
  fileInput.hidden = true;
  fileInput.id = idPrefix + '-file-input';

  const dirInput = el('input');
  dirInput.type = 'file';
  dirInput.multiple = true;
  dirInput.setAttribute('webkitdirectory', '');
  dirInput.hidden = true;
  dirInput.id = idPrefix + '-dir-input';

  const pickFileBtn = button('选择本机文件', () => fileInput.click(), 'secondary-button');
  pickFileBtn.id = idPrefix + '-pick-file';
  const pickDirBtn = button('选择本机目录', () => dirInput.click(), 'secondary-button');
  pickDirBtn.id = idPrefix + '-pick-dir';
  const clearBtn = button('清空', () => {
    items = [];
    skipped = [];
    render();
    onChange(getSelected());
  }, 'quiet');
  clearBtn.id = idPrefix + '-clear';
  clearBtn.hidden = true;
  actions.append(pickFileBtn, pickDirBtn, clearBtn, fileInput, dirInput);

  const pathRow = el('div', null, 'goal-local-refs-path');
  const pathInput = el('input');
  pathInput.type = 'text';
  pathInput.id = idPrefix + '-path-input';
  pathInput.placeholder = '或粘贴本机文件/目录路径（如 ~/Documents/notes）';
  pathInput.setAttribute('aria-label', '本机参考文件或目录路径');
  const inspectBtn = button('只读读取路径', inspectServerPath, 'secondary-button');
  inspectBtn.id = idPrefix + '-inspect-path';
  pathRow.append(pathInput, inspectBtn);

  const status = el('p', '', 'goal-local-refs-status');
  status.setAttribute('role', 'status');
  const list = el('div', null, 'goal-local-refs-list');

  box.append(head, actions);
  if (allowPathInput && request && config) box.append(pathRow);
  box.append(status, list);
  container.replaceChildren(box);

  function getSelected() {
    return items.filter(item => item.selected !== false);
  }

  function mergeItems(nextFiles, nextSkipped) {
    const byName = new Map(items.map(item => [item.name, item]));
    for (const f of nextFiles) {
      if (byName.size >= MAX_LOCAL_REF_FILES && !byName.has(f.name)) {
        nextSkipped.push({ name: f.name, reason: `单次最多选择 ${MAX_LOCAL_REF_FILES} 个文件` });
        continue;
      }
      byName.set(f.name, { ...f, selected: true });
    }
    items = [...byName.values()];
    skipped = nextSkipped.slice(0, 12);
    render();
    onChange(getSelected());
  }

  async function handleFileList(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const accepted = [];
    const ignored = [];
    for (const file of files) {
      const name = file.webkitRelativePath || file.name;
      if (isSensitiveLocalName(name)) {
        ignored.push({ name, reason: '隐私、凭据或二进制文件已自动跳过' });
        continue;
      }
      if (file.size > MAX_LOCAL_REF_FILE_BYTES) {
        ignored.push({ name, reason: '超过 32 KB 上限已跳过' });
        continue;
      }
      try {
        const text = await file.text();
        if (text.includes('\u0000')) {
          ignored.push({ name, reason: '二进制文件已跳过' });
          continue;
        }
        const truncated = text.length > MAX_LOCAL_REF_EXCERPT_CHARS;
        accepted.push({
          name,
          bytes: file.size,
          excerpt: truncated ? text.slice(0, MAX_LOCAL_REF_EXCERPT_CHARS) + '…' : text,
          truncated,
        });
      } catch {
        ignored.push({ name, reason: '无法作为 UTF-8 文本读取' });
      }
    }
    mergeItems(accepted, ignored);
  }

  async function inspectServerPath() {
    const raw = pathInput.value.trim();
    if (!raw) {
      status.textContent = '请输入本机文件或目录路径。';
      pathInput.focus();
      return;
    }
    inspectBtn.disabled = true;
    status.textContent = '正在只读检查本机路径…';
    try {
      const res = await request(outerCommandUrl(config, 'inspect_local_refs'), {
        path: raw,
        max_files: MAX_LOCAL_REF_FILES,
      });
      mergeItems(res.files || [], res.skipped || []);
      pathInput.value = '';
    } catch (error) {
      status.textContent = error.message || '无法读取该本机路径。';
    } finally {
      inspectBtn.disabled = false;
    }
  }

  function render() {
    list.replaceChildren();
    const selected = getSelected();
    clearBtn.hidden = items.length === 0 && skipped.length === 0;
    if (!items.length && !skipped.length) {
      status.textContent = '';
      return;
    }
    status.textContent = selected.length
      ? `已选 ${selected.length} 份只读参考文件（原件留在本机，提交时将把勾选文件摘录发给模型）。`
      : '未勾选任何参考文件（不会附带本机文件内容）。';
    for (const item of items) {
      const row = el('label', null, 'goal-local-ref-item');
      const cb = el('input');
      cb.type = 'checkbox';
      cb.checked = item.selected !== false;
      cb.onchange = () => {
        item.selected = cb.checked;
        render();
        onChange(getSelected());
      };
      row.append(
        cb,
        el('code', item.name, 'goal-local-ref-name'),
        el('small', formatBytes(item.bytes) + (item.truncated ? ' · 节选' : ''), 'goal-muted'),
      );
      list.append(row);
    }
    if (skipped.length) {
      const note = el('p', `已自动跳过 ${skipped.length} 项（${skipped.slice(0, 3).map(s => `${s.name}：${s.reason}`).join('；')}）`, 'goal-muted');
      list.append(note);
    }
  }

  fileInput.onchange = () => { handleFileList(fileInput.files); fileInput.value = ''; };
  dirInput.onchange = () => { handleFileList(dirInput.files); dirInput.value = ''; };

  return {
    getSelected,
    formatBlock: () => formatLocalRefsBlock(getSelected()),
    clear() {
      items = [];
      skipped = [];
      render();
      onChange([]);
    },
  };
}
