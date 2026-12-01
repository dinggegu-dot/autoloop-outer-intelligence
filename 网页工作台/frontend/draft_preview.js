// 封存初稿预览、静态 HTML 消毒、文件校验下载与本地草稿状态缓存。

import { markdown } from '../task_presentation.js';
import { formatReturnQuote, readArtifactTextPrefix } from './artifact_diff.js';
import { taskArtifactUrl, taskDraftPreviewUrl } from './config.js';
import { button, copy, details, el, textList } from './dom_helpers.js';
import { directionQuestion } from './ticket_projection.js';

export function draftPreviewKey(row, question) {
  if (!directionQuestion(question) || !question.draft_sha256) return '';
  return JSON.stringify([row.id, question.id, question.revision, question.candidate_digest, question.draft_sha256]);
}

export function stagedPreferenceKey(row, question) {
  if (!directionQuestion(question) || !question.draft_sha256) return '';
  return JSON.stringify([
    row.id, row.revision, row.goal_revision, row.acceptance_revision,
    question.id, question.revision, question.candidate_digest, question.draft_sha256,
  ]);
}

export function draftStore() {
  const content = new Map();
  const versions = new Map();
  return key => {
    if (!content.has(key)) {
      let saved;
      try { saved = JSON.parse(sessionStorage.getItem('autoloop-goal-draft:' + key)); } catch {}
      content.set(key, saved || {});
    }
    const draft = content.get(key);
    const persist = () => {
      try { sessionStorage.setItem('autoloop-goal-draft:' + key, JSON.stringify(draft)); } catch {}
    };
    const clearAll = () => {
      content.delete(key);
      versions.delete(key);
      try { sessionStorage.removeItem('autoloop-goal-draft:' + key); } catch {}
    };
    return {
      data: draft,
      version() { return versions.get(key) || 0; },
      save(fields) {
        if (Object.keys(fields).some(name => name !== 'requests')) {
          versions.set(key, (versions.get(key) || 0) + 1);
        }
        Object.assign(draft, fields);
        persist();
      },
      clearRequest(fingerprint) {
        if (draft.requests && Object.hasOwn(draft.requests, fingerprint)) {
          delete draft.requests[fingerprint];
          if (!Object.keys(draft.requests).length) delete draft.requests;
          if (Object.keys(draft).length) persist();
          else clearAll();
        }
      },
      clearIfVersion(expectedVersion, fingerprint) {
        if (fingerprint) this.clearRequest(fingerprint);
        if ((versions.get(key) || 0) === expectedVersion) clearAll();
      },
      clear: clearAll,
    };
  };
}

// 同一候选的预览与下载均由服务端复核归档字节。
export async function getFile(id, candidate, path, config) {
  const url = taskArtifactUrl(config, id, { candidate, path });
  const response = await fetch(url, { cache: 'no-store' });
  if (!response.ok) throw Error((await response.json().catch(() => ({}))).error || '文件暂不可读取');
  return response;
}

const staticElements = new Set(('article aside b blockquote br caption cite code col colgroup dd del div dl dt em figcaption figure footer h1 h2 h3 h4 h5 h6 header hr i ins kbd li main mark ol p pre q s samp section small span strong sub sup table tbody td tfoot th thead time tr u ul var').split(' '));
const inertWrappers = new Map([['a', 'span'], ['button', 'span'], ['details', 'div'], ['form', 'div'], ['label', 'span'], ['summary', 'div']]);
const skippedElements = new Set(('applet audio base canvas embed frame frameset head iframe link meta noscript object script style template title video').split(' '));

export function staticMarkup(source) {
  // 在惰性模板中解析，只把白名单元素和文本重建到工作台。原稿属性不会进入页面。
  const template = el('template');
  template.innerHTML = source;
  const result = document.createDocumentFragment();
  const pending = [[template.content.firstChild, result]];
  while (pending.length) {
    const [node, parent] = pending.pop();
    if (!node) continue;
    if (node.nextSibling) pending.push([node.nextSibling, parent]);
    if (node.nodeType === Node.TEXT_NODE) { parent.append(document.createTextNode(node.data)); continue; }
    if (node.nodeType !== Node.ELEMENT_NODE || node.namespaceURI !== 'http://www.w3.org/1999/xhtml' ||
        skippedElements.has(node.localName) || node.hasAttribute('hidden')) continue;
    const name = node.localName;
    if (name === 'img') {
      const alt = node.getAttribute('alt');
      if (alt) parent.append(el('span', '[图片 · ' + alt + ']', 'goal-muted'));
      continue;
    }
    const tag = staticElements.has(name) ? name : inertWrappers.get(name);
    const target = tag ? el(tag) : parent;
    if (tag) {
      if (tag === 'td' || tag === 'th') {
        for (const attr of ['colspan', 'rowspan']) {
          const value = node.getAttribute(attr);
          if (/^[1-9]\d?$/.test(value)) target.setAttribute(attr, value);
        }
      }
      parent.append(target);
    }
    if (node.firstChild) pending.push([node.firstChild, target]);
  }
  return result;
}

export function draftSource(content, label) {
  const source = el('pre', content, 'goal-draft-reader goal-draft-source');
  source.tabIndex = 0;
  source.setAttribute('aria-label', label);
  return source;
}

export function previewTextFile(id, candidate, path, parent, config, { onQuoteLine = null, versionLabel = '' } = {}) {
  const preview = details('预览 ' + path, 'preview-' + candidate + '/' + path);
  const content = el('div');
  content.textContent = '正在核对文件…';
  preview.append(content);
  parent.append(preview);
  let reading = false, done = false;
  preview.ontoggle = async () => {
    if (!preview.open || reading || done) return;
    reading = true;
    try {
      const response = await getFile(id, candidate, path, config);
      const { text, truncated } = await readArtifactTextPrefix(response, 12000);
      content.replaceChildren();
      if (/\.html?$/i.test(path)) {
        const reader = el('div', null, 'goal-draft-reader goal-draft-rendered');
        reader.tabIndex = 0;
        reader.setAttribute('aria-label', path + '静态正文');
        reader.append(staticMarkup(text));
        if (!reader.textContent.trim()) reader.append(el('p', '这份文件没有可预览的静态正文。'));
        content.append(reader);
      } else if (typeof onQuoteLine === 'function') {
        const linesBox = el('div', null, 'goal-quote-reader');
        linesBox.tabIndex = 0;
        linesBox.setAttribute('aria-label', path + '带行号可引用预览');
        const rows = text.replace(/\r\n/g, '\n').split('\n', 601);
        const limitedRows = rows.slice(0, 600);
        for (const [idx, lineText] of limitedRows.entries()) {
          const lineRow = el('div', null, 'goal-quote-line');
          lineRow.append(el('span', String(idx + 1), 'goal-diff-ln'), el('code', lineText || ' ', 'goal-diff-code'));
          if (lineText.trim()) {
            const btn = button('引用', () => {
              onQuoteLine({ path, lineNumber: idx + 1, text: lineText, formatted: formatReturnQuote(path, idx + 1, lineText, versionLabel) });
            }, 'goal-diff-quote');
            btn.title = '引用此行到退回修改意见';
            lineRow.append(btn);
          }
          linesBox.append(lineRow);
        }
        content.append(linesBox);
        if (rows.length > limitedRows.length && !truncated) content.append(el('small', '预览到此。完整内容可下载。', 'goal-muted'));
      } else content.append(draftSource(text, path + '文件内容'));
      if (truncated) content.append(el('small', '预览到此。完整内容可下载。', 'goal-muted'));
      done = true;
    } catch (error) {
      content.textContent = '暂无法核对文件。' + error.message;
    } finally {
      reading = false;
    }
  };
}

export function downloadFile(id, candidate, path, parent, label, config) {
  const node = button(label, async () => {
    if (node.disabled) return;
    node.disabled = true;
    status.textContent = '正在核对文件…';
    try {
      const response = await getFile(id, candidate, path, config);
      const object = URL.createObjectURL(await response.blob());
      const link = el('a');
      link.href = object;
      link.download = path.split('/').at(-1);
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(object), 1000);
      status.textContent = '文件已核对，浏览器正在下载。';
    } catch (error) {
      status.textContent = '文件暂无法核对。' + error.message;
    } finally {
      node.disabled = false;
    }
  });
  const status = el('small', '', 'goal-muted');
  status.setAttribute('role', 'status');
  parent.append(node, status);
}

export function showDraftFile(parent, file) {
  const { path, kind, content } = file;
  if (kind === 'html' || kind === 'markdown') {
    const reader = el('div', null, 'goal-draft-reader goal-draft-rendered');
    reader.tabIndex = 0;
    reader.setAttribute('aria-label', path + '静态预览');
    const parsed = staticMarkup(kind === 'markdown' ? markdown(content) : content);
    if (parsed.textContent?.trim() || parsed.querySelector('hr, table')) reader.append(parsed);
    else reader.append(el('p', '此文件没有可显示的静态正文，可查看完整源码。', 'goal-muted'));
    const source = details('查看完整源码', 'draft-source-' + path);
    source.append(draftSource(content, path + '完整源码'));
    parent.append(reader, source);
  } else if (kind === 'image' && /^data:image\/(?:png|jpeg|gif|webp|avif|bmp);base64,[a-z\d+/=]+$/i.test(content)) {
    const image = el('img', null, 'goal-draft-image');
    image.alt = path;
    image.src = content;
    parent.append(image);
  } else if (kind === 'text') {
    parent.append(draftSource(content, path + '完整内容'));
  } else {
    parent.append(el('p', '此文件格式暂不支持内嵌预览。', 'goal-muted'));
  }
}

export async function readDraftPreview(url, onInvalid) {
  const response = await fetch(url, { cache: 'no-store' });
  if (response.status === 403 || response.status === 409) {
    onInvalid(response.status);
    return null;
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(result.error || '封存初稿暂不可读取。');
  return result;
}

export function mountDraftPreview(parent, row, q, onManifest, onInvalid, config) {
  const card = el('section', null, 'goal-draft-preview');
  const disclosure = details('查看这版初稿', 'draft-preview-' + q.id);
  disclosure.className = 'goal-draft-disclosure';
  const title = disclosure.firstElementChild;
  title.id = 'goal-draft-title';
  card.setAttribute('aria-labelledby', title.id);
  const status = el('p', '', 'goal-muted');
  status.setAttribute('role', 'status');
  const loadAgain = button('重试读取初稿', () => loadManifest());
  loadAgain.hidden = true;
  const filePicker = el('label', '初稿文件');
  filePicker.hidden = true;
  const select = el('select');
  select.id = 'goal-draft-file';
  filePicker.append(select);
  const body = el('div');
  disclosure.append(filePicker, body);
  card.append(disclosure, status, loadAgain);
  parent.append(card);
  const files = new Map();
  const params = {
    question_id: q.id,
    question_revision: q.revision,
    candidate_digest: q.candidate_digest,
    draft_sha256: q.draft_sha256,
  };
  function read(path) {
    const query = path === undefined ? params : { ...params, path };
    return readDraftPreview(taskDraftPreviewUrl(config, row.id, query), code => {
      if (card.isConnected) onInvalid(code);
    });
  }
  function showFile(path) {
    for (const [key, panel] of files) panel.hidden = key !== path;
    if (files.has(path)) return;
    const panel = el('div', null, 'goal-draft-file');
    const feedback = el('p', '', 'goal-muted');
    feedback.setAttribute('role', 'status');
    const retry = button('重试读取文件', () => load());
    retry.hidden = true;
    panel.append(feedback, retry);
    files.set(path, panel);
    body.append(panel);
    async function load() {
      retry.hidden = true;
      feedback.textContent = '正在核对初稿文件…';
      try {
        const file = await read(path);
        if (file === null || !card.isConnected) return;
        if (file.path !== path || typeof file.content !== 'string') throw Error('初稿文件信息不一致。');
        feedback.textContent = '';
        showDraftFile(panel, file);
      } catch (error) {
        feedback.textContent = error.message;
        retry.hidden = false;
      }
    }
    load();
  }
  async function loadManifest() {
    loadAgain.hidden = true;
    status.textContent = '正在核对封存初稿…';
    try {
      const manifest = await read();
      if (manifest === null || !card.isConnected) return;
      if (!Array.isArray(manifest.files) || !manifest.files.length) throw Error('这版初稿没有可读取的封存文件。');
      for (const file of manifest.files) {
        const option = el('option', file.path);
        option.value = file.path;
        select.append(option);
      }
      filePicker.hidden = manifest.files.length === 1;
      if (filePicker.hidden) body.before(el('p', manifest.files[0].path, 'goal-muted'));
      status.textContent = '';
      const preferred = manifest.files.find(file => file.kind === 'html') ||
        manifest.files.find(file => file.kind === 'markdown') || manifest.files[0];
      select.value = preferred.path;
      select.onchange = () => showFile(select.value);
      if (disclosure.open) showFile(preferred.path);
      disclosure.ontoggle = () => { if (disclosure.open) showFile(select.value); };
      onManifest(manifest, path => {
        select.value = path;
        if (select.value !== path) return;
        disclosure.open = true;
        showFile(path);
        title.focus();
      });
    } catch (error) {
      status.textContent = error.message;
      loadAgain.hidden = false;
    }
  }
  loadManifest();
}

export function showAdvisor(parent, advisor, onOpenFile) {
  if (!advisor) return;
  copy(parent, '顾问看稿意见', advisor.summary);
  if (!advisor.observations?.length) return;
  parent.append(el('h4', '顾问指出的原文与问题'));
  const items = el('ul', null, 'goal-draft-observations');
  for (const observation of advisor.observations) {
    const item = el('li');
    item.append(button('在初稿中看 ' + observation.path, () => onOpenFile(observation.path), 'quiet'));
    if (observation.excerpt) item.append(el('blockquote', observation.excerpt, 'goal-copy-block'));
    item.append(el('p', observation.issue));
    items.append(item);
  }
  parent.append(items);
}

export function showDirection(parent, direction) {
  const scope = el('div', null, 'goal-direction-scope');
  if (direction.mode === 'keep') {
    copy(scope, '保留', '完整沿用这版初稿，所有文件原样保留。');
  } else {
    const changes = direction.changes || [], removed = direction.removed_paths || [];
    if (changes.length || removed.length) {
      const list = el('ul');
      for (const change of changes) {
        const item = el('li');
        item.append(el('strong', change.path));
        if (change.before) item.append(el('p', '原文 · ' + change.before, 'goal-copy-block'));
        const result = change.after ? (change.before ? '改为 · ' : '新增 · ') + change.after : '删除这段原文';
        item.append(el('p', result, 'goal-copy-block'));
        list.append(item);
      }
      for (const path of removed) list.append(el('li', '移除文件 · ' + path));
      scope.append(el('h4', '会修改'), list);
    }
    textList(scope, '会保留', direction.retained?.map(file =>
      file.path + (file.excerpt ? ' · 「' + file.excerpt + '」' : ' · 完整文件原样保留')));
    if (!direction.retained?.length) copy(scope, '会保留', '这个方向没有单列需要原样保留的原文或文件。');
  }
  parent.append(scope);
}
