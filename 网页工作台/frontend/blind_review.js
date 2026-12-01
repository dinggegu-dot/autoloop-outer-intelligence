// 盲评保密判定与评阅面板模块：被完整团队工单视图与降级只读视图共同引用，防止锁票前泄露。

import { copy, details, el, time } from './dom_helpers.js';

export const blindOutcomes = { win: '团队胜', tie: '相当', loss: '团队负', unrated: '未评' };

export const deliveriesOf = row => row?.execution?.goal_execution?.artifact_reviews || [];

export const sameBlindCandidate = (review, candidate) => Boolean(
  review && candidate &&
  review.candidate === candidate.assignment &&
  review.artifact_sha256 === candidate.artifact_sha256
);

export const blindRequired = (row, candidate) => sameBlindCandidate(row?.blind_review, candidate) ||
  Boolean(row?.acceptance_contract?.criteria?.some(item => item.required && item.verifier_id === 'blind-projection'));

export const degradedBlindRequired = (row, candidate) => blindRequired(row, candidate) ||
  Boolean(row?.blind_review) || Boolean(row?.blind_status);

export const currentBlindStatus = (row, candidate) => row?.execution
  ? sameBlindCandidate(row.blind_review, candidate) && row.blind_review.current !== false && row.blind_review.status
  : row?.blind_status;

export const blindLocked = (row, candidate) => currentBlindStatus(row, candidate) === 'locked';

export const canReadInnerRepairs = row => {
  const candidate = deliveriesOf(row).at(-1);
  return !blindRequired(row, candidate) || blindLocked(row, candidate) || row?.execution?.status === 'completed';
};

export const isProtectedBlindCandidate = (row, candidate) => {
  if (!degradedBlindRequired(row, candidate)) return false;
  if (row?.execution?.status === 'completed') return false;
  return !blindLocked(row, candidate);
};

export const canReadPriorDeliveries = row => !degradedBlindRequired(row, null) || row?.execution?.status === 'completed';

export function lockedBlindResult(review, parent) {
  const actor = review.lock?.operator_kind === 'acceptance_test' ? '测试操作员' : '本人';
  parent.append(el('p', actor + '评语已锁定。'));
  if (!review.result) {
    parent.append(el('p', '正在核对逐例结果。'));
    return;
  }
  const { counts, cases } = review.result;
  parent.append(el('p', '团队胜 ' + counts.wins + ' · 平 ' + counts.ties + ' · 负 ' + counts.losses + ' · 未评 ' + counts.unrated));
  const measures = review.runtime_measures;
  if (measures?.baseline && measures.team) {
    const describe = arm => arm.calls + ' 轮 / ' + (arm.model_wall_ms / 1000).toFixed(1) + ' 秒';
    parent.append(el('p', '单 Sol ' + describe(measures.baseline) + ' · 团队 ' + describe(measures.team) + ' · 人工转述 ' + measures.human_relays + ' 次', 'goal-muted'));
  }
  const results = details('逐例结果与原话', 'blind-results-' + review.experiment_id);
  for (const item of cases) {
    results.append(
      el('h4', item.id + ' · ' + (blindOutcomes[item.outcome] || '待核对')),
      el('p', item.reason || '未留理由', 'goal-copy-block'),
    );
  }
  parent.append(results);
}

export function displayBlindHistory(row, parent, { call, getFocused }) {
  const current = row.blind_review;
  const history = (row.blind_history || []).filter(item => item.status === 'locked' &&
    (item.experiment_id !== current?.experiment_id || current?.status !== 'locked'));
  if (!history.length) return;
  const candidates = [...deliveriesOf(row), ...(row.prior_deliveries || [])];
  const section = details('历史盲评', 'blind-history');
  parent.append(section);
  for (const item of history) {
    const candidate = candidates.find(entry => entry.assignment === item.candidate);
    const label = candidate ? '交付 v' + candidate.sequence : '试验 ' + item.experiment_id;
    const record = details(label + ' · ' + time(item.locked_at), 'blind-history-' + item.experiment_id);
    const body = el('div');
    record.append(body);
    section.append(record);
    let loading = false, done = false;
    record.ontoggle = async () => {
      if (!record.open || loading || done) return;
      loading = true;
      body.textContent = '正在读取旧版评语…';
      try {
        const response = await call('get', { ticket_id: row.id, experiment_id: item.experiment_id });
        if (!record.isConnected || getFocused() !== row.id) return;
        const review = response.blind_review;
        if (response.id !== row.id || review?.status !== 'locked' || review.experiment_id !== item.experiment_id ||
            review.candidate !== item.candidate) {
          throw Error('旧版评语的绑定信息暂无法核对');
        }
        body.replaceChildren();
        lockedBlindResult(review, body);
        done = true;
      } catch (error) {
        body.textContent = error.message + '。收起后可重新打开。';
      } finally {
        loading = false;
      }
    };
  }
}

export function displayBlindReview(row, candidate, parent, {
  supportsExperiments,
  getDraft,
  actionStatus,
  writeButton,
  approveAction,
  perform,
}) {
  const review = row.blind_review;
  const section = el('section', null, 'goal-blind');
  section.id = 'goal-section-blind-review';
  section.append(el('h4', '逐例盲评'));
  parent.append(section);
  if (!sameBlindCandidate(review, candidate) || review.status === 'superseded') {
    section.append(el('p', '正在核对本版的匿名材料。', 'goal-muted'));
    return;
  }
  section.append(el('p', '交付 v' + candidate.sequence + ' · 试验 ' + review.experiment_id));
  const version = details('查看匿名材料摘要', 'blind-manifest');
  version.append(el('code', review.manifest_digest));
  section.append(version);
  if (review.status === 'locked') {
    lockedBlindResult(review, section);
    return;
  }
  const cases = review.projection?.cases;
  if (review.status !== 'awaiting_ballot' || candidate.state !== 'pending' || !cases?.length) return;
  if (!supportsExperiments) {
    section.append(el('p', '这版安排了匿名评阅，请核对本单的验收安排。', 'goal-muted'));
    return;
  }
  const draft = getDraft(row.id + '/blind/' + review.experiment_id + '/' + review.manifest_digest);
  section.append(el('p', '逐例比较甲和乙。选甲、乙或相当时请写理由，也可以留为未评。'));
  const judgments = new Map();
  const form = el('form');
  for (const current of cases) {
    const group = el('fieldset', null, 'goal-blind-case');
    group.append(el('legend', current.id), el('p', current.context, 'goal-copy-block'));
    copy(group, '说话者原话', current.speaker);
    const sides = el('div', null, 'goal-blind-options');
    for (const [label, value] of [['甲', current.option_a], ['乙', current.option_b]]) {
      const side = el('div');
      copy(side, label, value);
      sides.append(side);
    }
    group.append(sides);
    const fields = draft.data.cases?.[current.id] || {};
    const select = el('select'), label = el('label', '你的判断');
    select.id = 'goal-blind-choice-' + current.id;
    for (const [key, title] of [['', '未评'], ['a', '甲'], ['b', '乙'], ['tie', '相当']]) {
      const option = el('option', title);
      option.value = key;
      select.append(option);
    }
    select.value = fields.choice || '';
    label.append(select);
    group.append(label);
    const reasonLabel = el('label', '理由');
    const reason = el('textarea');
    reason.id = 'goal-blind-reason-' + current.id;
    reason.rows = 2;
    reason.maxLength = 2000;
    reason.value = fields.reason || '';
    reasonLabel.append(reason);
    group.append(reasonLabel);
    const save = () => {
      reason.required = Boolean(select.value);
      draft.save({ cases: { ...draft.data.cases, [current.id]: { choice: select.value, reason: reason.value } } });
    };
    select.onchange = reason.oninput = save;
    reason.required = Boolean(select.value);
    judgments.set(current.id, { select, reason });
    form.append(group);
  }
  const feedback = actionStatus(form);
  const submit = writeButton('查看并锁定本版评语', 'goal-lock-blind-ballot', () => {
    const records = [...judgments].map(([id, { select, reason }]) => ({ id, choice: select.value || null, reason: reason.value }));
    const missing = records.find(item => (item.choice || item.reason) && !item.reason.trim());
    if (missing) {
      feedback.textContent = '请填写 ' + missing.id + ' 的理由，或将本例留为未评。';
      judgments.get(missing.id).reason.focus();
      return;
    }
    const rated = records.filter(item => item.choice).length;
    approveAction(
      '锁定交付 v' + candidate.sequence + ' 的评语',
      '试验 ' + review.experiment_id + ' · 匿名材料 ' + review.manifest_digest.slice(0, 12) + ' · 已评 ' + rated + ' 例 · 未评 ' + (records.length - rated) + ' 例。\n确认后，本版评价会固定在你刚读的匿名材料上，随后显示评阅结果。',
      '确认锁定',
      () => perform(row, 'lock_blind_ballot', {
        experiment_id: review.experiment_id,
        manifest_digest: review.manifest_digest,
        judgments: records,
      }, feedback, '本版评语已锁定。', draft, 'blind-review'),
    );
  }, true);
  form.onsubmit = event => { event.preventDefault(); };
  form.append(submit);
  section.append(form);
}
