// 零依赖多版本成果行级 Diff 视图与原文级退回批注工具。
// 所有输出均通过 DOM textContent 渲染（绝不使用 innerHTML），且严禁用于盲评未锁票候选。

import { taskArtifactUrl } from './config.js';
import { button, details, el } from './dom_helpers.js';
import { canReadPriorDeliveries, isProtectedBlindCandidate } from './blind_visibility.js';

const TEXT_FILE_RE = /\.(html?|md|txt|csv|json|js|mjs|cjs|ts|tsx|jsx|py|css|scss|sh|ya?ml|toml|sql|xml|svg)$/i;
const MAX_DIFF_LINES = 600;
const MAX_LCS_CELLS = 160000;
const MAX_DIFF_BYTES = 128 * 1024;
const MAX_CACHED_ARTIFACTS = 8;

export function isDiffableFile(path) {
  return typeof path === 'string' && TEXT_FILE_RE.test(path);
}

export function formatReturnQuote(path, lineNumber, text, versionLabel = '') {
  const cleaned = String(text || '').replace(/\r?\n/g, ' ').trim();
  const clipped = cleaned.length > 180 ? cleaned.slice(0, 180) + '…' : cleaned;
  const file = String(path).replace(/[\r\n]/g, ' ');
  const loc = Number.isInteger(lineNumber) && lineNumber > 0 ? `${file}:L${lineNumber}` : file;
  return `> [${versionLabel ? versionLabel + ' · ' : ''}${loc}] ${clipped}`;
}

export async function readArtifactTextPrefix(response, byteLimit) {
  const reader = response.body?.getReader();
  if (!reader) return { text: '', truncated: false };
  const decoder = new TextDecoder();
  let remaining = byteLimit;
  let text = '';
  let truncated = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      text += decoder.decode(value.subarray(0, remaining), { stream: true });
      if (value.length > remaining) { truncated = true; break; }
      remaining -= value.length;
    }
    if (!truncated) text += decoder.decode();
    return { text, truncated };
  } finally {
    if (truncated) reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export function computeLineDiff(beforeText, afterText, { maxLines = MAX_DIFF_LINES } = {}) {
  const aRaw = String(beforeText ?? '').replace(/\r\n/g, '\n').split('\n', maxLines + 1);
  const bRaw = String(afterText ?? '').replace(/\r\n/g, '\n').split('\n', maxLines + 1);
  const truncated = aRaw.length > maxLines || bRaw.length > maxLines;
  const a = aRaw.slice(0, maxLines);
  const b = bRaw.slice(0, maxLines);

  // 裁剪共同前后缀以显著缩小 LCS 动态规划矩阵
  let prefix = 0;
  while (prefix < a.length && prefix < b.length && a[prefix] === b[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < a.length - prefix &&
    suffix < b.length - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix += 1;
  }

  const midA = a.slice(prefix, a.length - suffix);
  const midB = b.slice(prefix, b.length - suffix);
  const lines = [];

  for (let i = 0; i < prefix; i += 1) {
    lines.push({ type: 'same', oldLine: i + 1, newLine: i + 1, text: a[i] });
  }

  if (midA.length * midB.length > MAX_LCS_CELLS) {
    // 极大文件退化为块级删除/新增展示，避免阻塞主线程
    for (let i = 0; i < midA.length; i += 1) {
      lines.push({ type: 'del', oldLine: prefix + i + 1, newLine: null, text: midA[i] });
    }
    for (let j = 0; j < midB.length; j += 1) {
      lines.push({ type: 'add', oldLine: null, newLine: prefix + j + 1, text: midB[j] });
    }
  } else {
    const m = midA.length;
    const n = midB.length;
    const stride = n + 1;
    const dp = new Uint32Array((m + 1) * stride);
    for (let i = m - 1; i >= 0; i -= 1) {
      for (let j = n - 1; j >= 0; j -= 1) {
        if (midA[i] === midB[j]) dp[i * stride + j] = dp[(i + 1) * stride + (j + 1)] + 1;
        else dp[i * stride + j] = Math.max(dp[(i + 1) * stride + j], dp[i * stride + (j + 1)]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (midA[i] === midB[j]) {
        lines.push({ type: 'same', oldLine: prefix + i + 1, newLine: prefix + j + 1, text: midA[i] });
        i += 1;
        j += 1;
      } else if (dp[(i + 1) * stride + j] >= dp[i * stride + (j + 1)]) {
        lines.push({ type: 'del', oldLine: prefix + i + 1, newLine: null, text: midA[i] });
        i += 1;
      } else {
        lines.push({ type: 'add', oldLine: null, newLine: prefix + j + 1, text: midB[j] });
        j += 1;
      }
    }
    while (i < m) {
      lines.push({ type: 'del', oldLine: prefix + i + 1, newLine: null, text: midA[i] });
      i += 1;
    }
    while (j < n) {
      lines.push({ type: 'add', oldLine: null, newLine: prefix + j + 1, text: midB[j] });
      j += 1;
    }
  }

  for (let k = 0; k < suffix; k += 1) {
    const oldIdx = a.length - suffix + k;
    const newIdx = b.length - suffix + k;
    lines.push({ type: 'same', oldLine: oldIdx + 1, newLine: newIdx + 1, text: a[oldIdx] });
  }

  let added = 0;
  let removed = 0;
  let unchanged = 0;
  for (const row of lines) {
    if (row.type === 'add') added += 1;
    else if (row.type === 'del') removed += 1;
    else unchanged += 1;
  }
  return { lines, stats: { added, removed, unchanged }, truncated };
}

export function diffFileEntries(oldVersion, newVersion) {
  const oldFiles = oldVersion?.files || {};
  const newFiles = newVersion?.files || {};
  const names = [...new Set([...Object.keys(oldFiles), ...Object.keys(newFiles)])].sort();
  return names.filter(isDiffableFile).map(path => {
    const oldSha = oldFiles[path];
    const newSha = newFiles[path];
    const status = !oldSha ? 'added' : !newSha ? 'removed' : oldSha === newSha ? 'unchanged' : 'modified';
    return { path, status, oldSha: oldSha || null, newSha: newSha || null };
  });
}

export function mountArtifactDiffViewer({
  container,
  row,
  versions,
  config,
  onQuoteLine = null,
  fetchImpl = (...args) => fetch(...args),
} = {}) {
  if (!container || !Array.isArray(versions) || versions.length < 2 || !canReadPriorDeliveries(row)) return null;
  const valid = versions.filter(v => v && v.assignment && v.files);
  if (valid.length < 2 || valid.some(version => isProtectedBlindCandidate(row, version))) return null;

  const versionLabel = (v, index) => {
    const round = v.round ? `第 ${v.round} 轮 · ` : '';
    const seq = v.sequence ? `v${v.sequence}` : `版本 ${index + 1}`;
    const state = { pending: '待签收', accepted: '已签收', returned: '已退回', cancelled: '已取消' }[v.state] || '';
    return [round + seq, state].filter(Boolean).join(' · ');
  };

  const box = details('版本对比（Diff 视图）', 'artifact-diff-' + row.id, false, 'goal-diff-box');
  box.id = 'goal-section-diff';
  const controls = el('div', null, 'goal-diff-controls');

  const oldSelect = el('select');
  oldSelect.id = 'goal-diff-old-version';
  oldSelect.setAttribute('aria-label', '选择旧版本');
  const newSelect = el('select');
  newSelect.id = 'goal-diff-new-version';
  newSelect.setAttribute('aria-label', '选择新版本');

  valid.forEach((v, idx) => {
    const o1 = el('option', versionLabel(v, idx));
    o1.value = String(idx);
    oldSelect.append(o1);
    const o2 = el('option', versionLabel(v, idx));
    o2.value = String(idx);
    newSelect.append(o2);
  });
  // 默认对比“上一版 vs 当前最新一版”
  oldSelect.value = String(valid.length - 2);
  newSelect.value = String(valid.length - 1);

  const fileSelect = el('select');
  fileSelect.id = 'goal-diff-file';
  fileSelect.setAttribute('aria-label', '选择对比文件');

  const onlyChangesToggle = el('input');
  onlyChangesToggle.type = 'checkbox';
  onlyChangesToggle.id = 'goal-diff-only-changes';
  const toggleLabel = el('label', null, 'goal-diff-toggle');
  toggleLabel.append(onlyChangesToggle, el('span', '仅看变更行'));

  const statsEl = el('span', '', 'goal-diff-stats');
  const statusEl = el('p', '', 'goal-muted');
  const output = el('div', null, 'goal-diff-view');
  const textCache = new Map();

  async function readArtifactText(version, path, signal) {
    if (!version?.files?.[path]) return { text: '', truncated: false };
    const key = `${version.assignment}::${path}`;
    if (textCache.has(key)) return textCache.get(key);
    const url = taskArtifactUrl(config, row.id, { path, candidate: version.assignment });
    const response = await fetchImpl(url, { credentials: 'same-origin', cache: 'no-store', signal });
    if (!response.ok) throw Error(`读取 ${path} 失败（HTTP ${response.status}）`);
    const prefix = await readArtifactTextPrefix(response, MAX_DIFF_BYTES);
    if (textCache.size >= MAX_CACHED_ARTIFACTS) textCache.delete(textCache.keys().next().value);
    textCache.set(key, prefix);
    return prefix;
  }

  let renderToken = 0;
  let activeRead = null;

  function syncFiles() {
    const oldV = valid[Number(oldSelect.value)] || valid[0];
    const newV = valid[Number(newSelect.value)] || valid[valid.length - 1];
    const entries = diffFileEntries(oldV, newV);
    const previous = fileSelect.value;
    fileSelect.replaceChildren();
    const labels = { modified: '已改', added: '新增', removed: '已删', unchanged: '未变' };
    for (const entry of entries) {
      const opt = el('option', `${entry.path}（${labels[entry.status]}）`);
      opt.value = entry.path;
      fileSelect.append(opt);
    }
    const preferred = entries.find(e => e.path === previous) ||
      entries.find(e => e.status !== 'unchanged') ||
      entries[0];
    if (preferred) fileSelect.value = preferred.path;
    return entries;
  }

  async function renderDiff() {
    const token = ++renderToken;
    activeRead?.abort();
    activeRead = null;
    const oldV = valid[Number(oldSelect.value)] || valid[0];
    const newV = valid[Number(newSelect.value)] || valid[valid.length - 1];
    const path = fileSelect.value;
    output.replaceChildren();
    statsEl.textContent = '';
    if (!path) {
      statusEl.textContent = '这两个版本中没有可对比的文本或代码文件。';
      return;
    }
    if (oldV.assignment === newV.assignment) {
      statusEl.textContent = '请选择两个不同的交付版本进行对比。';
      return;
    }
    statusEl.textContent = '正在加载版本内容并计算差异…';
    const controller = new AbortController();
    activeRead = controller;
    try {
      const [before, after] = await Promise.all([
        readArtifactText(oldV, path, controller.signal),
        readArtifactText(newV, path, controller.signal),
      ]);
      if (token !== renderToken || !box.isConnected) return;
      const diff = computeLineDiff(before.text, after.text);
      const truncated = before.truncated || after.truncated || diff.truncated;
      const onlyChanges = Boolean(onlyChangesToggle.checked);
      statsEl.textContent = `+${diff.stats.added} / -${diff.stats.removed} 行`;
      statusEl.textContent = truncated ? `${path} 仅对比文件开头。完整文件可下载。`
        : diff.stats.added === 0 && diff.stats.removed === 0 ? `${path} 在两个版本中内容完全一致。` : '';

      const table = el('div', null, 'goal-diff-lines');
      const rows = onlyChanges
        ? diff.lines.filter((line, idx, arr) => {
          if (line.type !== 'same') return true;
          return arr.slice(Math.max(0, idx - 2), idx + 3).some(n => n.type !== 'same');
        })
        : diff.lines;

      for (const line of rows) {
        const lineEl = el('div', null, 'goal-diff-line is-' + line.type);
        const oldNum = el('span', line.oldLine == null ? '' : String(line.oldLine), 'goal-diff-ln');
        const newNum = el('span', line.newLine == null ? '' : String(line.newLine), 'goal-diff-ln');
        const marker = el('span', line.type === 'add' ? '+' : line.type === 'del' ? '-' : ' ', 'goal-diff-mark');
        const code = el('code', line.text || ' ', 'goal-diff-code');
        lineEl.append(oldNum, newNum, marker, code);
        if (onQuoteLine && line.text.trim()) {
          const fromOld = line.newLine == null;
          const lineNo = fromOld ? line.oldLine : line.newLine;
          const version = fromOld ? oldV : newV;
          const label = versionLabel(version, valid.indexOf(version));
          const quoteBtn = button('引用', () => {
            onQuoteLine({ path, lineNumber: lineNo, text: line.text, formatted: formatReturnQuote(path, lineNo, line.text, label) });
          }, 'goal-diff-quote');
          quoteBtn.title = '引用此行到退回修改意见';
          lineEl.append(quoteBtn);
        }
        table.append(lineEl);
      }
      output.append(table);
    } catch (error) {
      if (token !== renderToken) return;
      statusEl.textContent = error.message || '版本对比加载失败，请重试。';
    } finally {
      if (activeRead === controller) {
        controller.abort();
        activeRead = null;
      }
    }
  }

  const oldGroup = el('label', '旧版 ');
  oldGroup.append(oldSelect);
  const newGroup = el('label', '新版 ');
  newGroup.append(newSelect);
  const fileGroup = el('label', '文件 ');
  fileGroup.append(fileSelect);
  controls.append(oldGroup, newGroup, fileGroup, toggleLabel, statsEl);
  box.append(controls, statusEl, output);

  syncFiles();
  oldSelect.onchange = newSelect.onchange = () => { syncFiles(); if (box.open) renderDiff(); };
  fileSelect.onchange = onlyChangesToggle.onchange = () => { if (box.open) renderDiff(); };
  box.addEventListener('toggle', () => {
    if (box.open) renderDiff();
    else { ++renderToken; activeRead?.abort(); activeRead = null; }
  });
  container.append(box);
  return { box, renderDiff };
}
