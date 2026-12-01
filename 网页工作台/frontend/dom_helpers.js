// 共享轻量 DOM 构建与焦点/折叠位置保持工具。

export const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};

export const renderValue = value => typeof value === 'string'
  ? value
  : value?.description || JSON.stringify(value) || '';

export const time = value => value && !Number.isNaN(Date.parse(value))
  ? new Date(value).toLocaleString('zh-CN', { hour12: false })
  : '';

export function button(label, action, kind = '') {
  const node = el('button', label, 'goal-button' + (kind ? ' ' + kind : ''));
  node.type = 'button';
  node.onclick = action;
  return node;
}

export function details(title, id, open = false, cls = '') {
  const box = el('details', null, cls);
  box.open = open;
  box.dataset.disclosure = id;
  box.append(el('summary', title));
  return box;
}

export function textList(parent, title, items) {
  if (!Array.isArray(items) || !items.length) return;
  if (title) parent.append(el('h4', title));
  const list = el('ul');
  for (const item of items) list.append(el('li', renderValue(item)));
  parent.append(list);
}

export function copy(parent, title, content) {
  if (content == null || content === '') return;
  parent.append(el('h4', title), el('p', renderValue(content), 'goal-copy-block'));
}

export function position(parent) {
  const active = parent.contains(document.activeElement) ? document.activeElement : null;
  return {
    id: active?.id,
    start: active?.selectionStart,
    end: active?.selectionEnd,
    open: new Map([...parent.querySelectorAll('details[data-disclosure]')].map(e => [e.dataset.disclosure, e.open])),
  };
}

export function restorePosition(parent, saved) {
  for (const item of parent.querySelectorAll('details[data-disclosure]')) {
    if (saved.open.has(item.dataset.disclosure)) item.open = saved.open.get(item.dataset.disclosure);
  }
  const active = saved.id && document.getElementById(saved.id);
  if (active && active !== document.activeElement && parent.contains(active) && !active.disabled) {
    active.focus({ preventScroll: true });
    if (Number.isInteger(saved.start)) active.setSelectionRange(saved.start, saved.end);
  }
}
