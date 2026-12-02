// 在本机整理澄清选项。正式发送使用原单的提交与接收方确认流程。

import { button, details, el } from './dom_helpers.js';

export function formatDecisionBoardSummary(board) {
  if (!board || typeof board !== 'object') return '';
  if (board.summary_line) return String(board.summary_line);
  const facts = Array.isArray(board.auto_resolved_facts) ? board.auto_resolved_facts.length : 0;
  const defaults = Array.isArray(board.auto_defaults) ? board.auto_defaults.length : 0;
  const assumptions = Array.isArray(board.assumption_log) ? board.assumption_log.length : 0;
  const questions = Array.isArray(board.load_bearing_questions) ? board.load_bearing_questions.length : 0;
  return `已自动查明 ${facts} 项背景 · ${defaults} 项按默认推进 · ${assumptions} 项记入假设账本 · 仅剩 ${questions} 个关键决定`;
}

export function mountDecisionBoard({
  container,
  board,
  dag = null,
  onSubmit,
  saved = {},
  onChange = () => {},
  disabled = false,
} = {}) {
  if (!container || !board || typeof board !== 'object') return null;

  const questions = Array.isArray(board.load_bearing_questions) ? board.load_bearing_questions : [];
  const selections = Object.create(null);
  const customNotes = Object.assign(Object.create(null), saved.customNotes);
  for (const q of questions) {
    selections[q.question_id] = saved.selections?.[q.question_id] || String(q.recommended_option_id || q.options?.[0]?.id || '');
  }

  const root = el('section', null, 'goal-decision-board');
  root.dataset.boardId = String(board.board_id || '');

  const head = el('div', null, 'goal-decision-board-head');
  head.append(
    el('strong', `前置确认决策板（第 ${board.round_index || 1}/${board.max_rounds || 2} 轮）`),
    el('p', formatDecisionBoardSummary(board), 'goal-muted'),
  );
  root.append(head);

  if (Array.isArray(board.skeleton_preview) && board.skeleton_preview.length) {
    const skel = el('div', null, 'goal-skeleton-box');
    skel.append(el('strong', '影响范围与交付骨架预览'));
    const ul = el('ul');
    for (const line of board.skeleton_preview) {
      ul.append(el('li', String(line)));
    }
    skel.append(ul);
    root.append(skel);
  }

  if (dag && Array.isArray(dag.packages) && dag.packages.length) {
    const dagBar = el('div', null, 'goal-dag-strip');
    const pkgNames = dag.packages.map(p => `${p.title}（${(p.write_paths || []).join(', ')}）`).join('  ‖  ');
    dagBar.append(
      el('strong', `工作包依赖预览（${dag.packages.length} 个工作包）`),
      el('p', pkgNames, 'goal-muted'),
    );
    root.append(dagBar);
  }

  const facts = Array.isArray(board.auto_resolved_facts) ? board.auto_resolved_facts : [];
  const defaults = Array.isArray(board.auto_defaults) ? board.auto_defaults : [];
  const assumptions = Array.isArray(board.assumption_log) ? board.assumption_log : [];
  if (facts.length || defaults.length || assumptions.length) {
    const fold = details(
      `查看已自动查明的 ${facts.length} 项事实、${defaults.length} 项默认决策与 ${assumptions.length} 项假设`,
      'decision-board-recon',
    );
    if (facts.length) {
      fold.append(el('h5', '静默侦察已查明（免追问）'));
      const fl = el('ul');
      for (const f of facts) fl.append(el('li', `${f.summary}（出处：${f.source}）`));
      fold.append(fl);
    }
    if (defaults.length) {
      fold.append(el('h5', '低风险可逆项（已默认采用）'));
      const dl = el('ul');
      for (const d of defaults) dl.append(el('li', `${d.topic}：${d.default_decision || d.reason}`));
      fold.append(dl);
    }
    if (assumptions.length) {
      fold.append(el('h5', '执行期假设账本（交付 Diff 高亮复核）'));
      const al = el('ul');
      for (const a of assumptions) al.append(el('li', `${a.topic}：${a.default_decision || a.reason}`));
      fold.append(al);
    }
    root.append(fold);
  }

  for (const [idx, q] of questions.entries()) {
    const fieldset = el('fieldset', null, 'goal-decision-question');
    const legend = el('legend', `${idx + 1}. ${q.title}${q.anchor_ref ? ` · ${q.anchor_ref}` : ''}`);
    fieldset.append(legend);
    if (q.why_it_matters) fieldset.append(el('p', q.why_it_matters, 'goal-muted'));

    if (Array.isArray(q.contrast_diffs) && q.contrast_diffs.length) {
      const diffs = el('div', null, 'goal-contrast-diffs');
      diffs.append(el('strong', '并发对比提炼的核心差异：'));
      const ul = el('ul');
      for (const d of q.contrast_diffs) ul.append(el('li', String(d)));
      diffs.append(ul);
      fieldset.append(diffs);
    }

    const choices = el('div', null, 'goal-choices');
    for (const opt of (q.options || [])) {
      const optId = String(opt.id || '');
      const card = el('label', null, 'goal-option goal-clarify-card' + (opt.recommended ? ' is-recommended' : ''));
      const radio = el('input');
      radio.type = 'radio';
      radio.name = `board-${board.board_id}-${q.question_id}`;
      radio.value = optId;
      radio.checked = selections[q.question_id] === optId;
      radio.disabled = disabled;
      radio.onchange = () => {
        selections[q.question_id] = optId;
        onChange({ selections: { ...selections }, customNotes: { ...customNotes } });
      };
      const copyBox = el('span', null, 'goal-clarify-copy');
      const titleRow = el('span', null, 'goal-clarify-title-row');
      titleRow.append(el('strong', String(opt.label || optId)));
      if (opt.recommended) titleRow.append(el('small', '推荐', 'goal-proposal-badge'));
      copyBox.append(titleRow);
      if (opt.description) copyBox.append(el('span', String(opt.description), 'goal-sample-text'));
      if (opt.risk) copyBox.append(el('small', `需注意风险：${opt.risk}`, 'goal-muted'));
      card.append(radio, copyBox);
      choices.append(card);
    }
    fieldset.append(choices);

    if (q.allow_custom_note !== false) {
      const note = el('input');
      note.type = 'text';
      note.className = 'goal-decision-note';
      note.placeholder = '可选：补充你的特殊要求（不填则直接采用上面点选的方案）';
      note.maxLength = 300;
      note.disabled = disabled;
      note.value = customNotes[q.question_id] || '';
      note.oninput = () => {
        customNotes[q.question_id] = note.value.trim();
        onChange({ selections: { ...selections }, customNotes: { ...customNotes } });
      };
      fieldset.append(note);
    }
    root.append(fieldset);
  }

  const actions = el('div', null, 'goal-actions');
  const oneClickBtn = button('采用本轮推荐选项', () => {
    onSubmit?.({
      board_id: board.board_id,
      use_all_recommended: true,
      custom_notes: { ...customNotes },
    });
  }, 'primary');
  oneClickBtn.id = 'goal-decision-board-recommended';
  oneClickBtn.disabled = disabled;

  const customSubmitBtn = button(questions.length ? '采用当前选择' : '整理澄清答复', () => {
    onSubmit?.({
      board_id: board.board_id,
      use_all_recommended: false,
      selections: { ...selections },
      custom_notes: { ...customNotes },
    });
  }, 'quiet');
  customSubmitBtn.id = 'goal-decision-board-submit';
  customSubmitBtn.disabled = disabled;

  actions.append(oneClickBtn, customSubmitBtn);
  root.append(actions);

  container.replaceChildren(root);
  return { root, getSelections: () => ({ ...selections }), getCustomNotes: () => ({ ...customNotes }) };
}
