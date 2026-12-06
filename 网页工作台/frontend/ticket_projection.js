// 团队工单与普通工单状态投影、队列排序、阶段映射与审稿记录提取。

import { blindRequired, canReadTechnicalReceipts, currentBlindStatus, deliveriesOf } from './blind_visibility.js';
import { el } from './dom_helpers.js';

export const queues = {
  decision: ['等你拍板', '现在没有需要你决定的事'],
  flight: ['正在推进', '当前没有正在推进的工单'],
  delivery: ['已交付', '交付后，成果会出现在这里'],
  dock: ['已暂停与取消', '没有已暂停或取消的工单'],
  unknown: ['待核对', '没有待核对的工单'],
};

export const formalQueueLabels = { decision: '待我决定', dock: '暂停或取消' };

export const tabs = { progress: '进度', artifacts: '成果与验收', decisions: '决定与记录' };

export const anchors = {
  mission: 'progress', decision: 'progress', scope: 'progress', criteria: 'progress',
  budget: 'progress', progress: 'progress', checks: 'artifacts', artifacts: 'artifacts', 'blind-review': 'artifacts',
  continue: 'artifacts', versions: 'artifacts',
  feedback: 'decisions', revisions: 'decisions', 'outer-history': 'decisions', timeline: 'decisions', decisions: 'decisions',
};

export const innerRepairStates = {
  repairing: '执行者正在返修', rechecking: '负责人正在复验新版',
  passed: '负责人复验通过', blocked: '返修受阻', waiting: '原版和问题已保存，等待续办',
  waiting_review: '新版已保存，等待负责人复验',
};

export const teamReviewModes = {
  adaptive_review: { label: '简单直接做，复杂再比较', scope: '简单工单直接实施，复杂工单先比较方案，只有重要取舍需要你决定。' },
  review: { label: '主动比较双方案并审稿', scope: '负责人和顾问分别提出方案，确定做法后，由顾问查看初稿并提出修改意见。' },
  review_and_decide: { label: '分步交付，第 2 步请我定方向', scope: '适合至少两步能分别验收的工单。第 2 步初稿完成后请你定方向。' },
};

export const phases = { plan: '规划', replan: '重新规划', execute: '实施', repair: '修复', review: '独立核验', coordinate: '协调', package: '工作包' };
export const stepStates = { completed: '已完成', done: '已完成', running: '正在进行', in_progress: '正在进行', executing: '正在进行', pending: '待开始', failed: '未通过' };
export const assignmentStates = { pending: '待投递', queued: '已排队', dispatched: '已派发', settled: '已结算', cancelled: '已取消', unknown: '待核对' };
export const roleLabels = {
  intake: '接单与决策板', acceptance: '验收契约设计', coordinator: '跨阶段协调',
  lead: '负责人', advisor: '只读顾问', design_advisor: '复杂设计顾问',
  implementer: '执行者', reviewer: '复核者', steward: '复盘管家',
};
export const effortLabels = { low: '低', medium: '中等', high: '高', xhigh: '超高', max: '最高', auto: '自动' };

export const titleOf = row => row.workbench_name || row.goal_contract?.goal_statement || row.summary || row.name || row.id;
export const preferenceOf = row => row.execution?.pending_preference || row.pending_preference;
export const proposalQuestion = question => question?.decision_kind === 'proposal_choice';
export const canContinue = row => row.continuation?.can_start === true && row.continuation.base?.assignment &&
  row.continuation.base.artifact_sha256 && row.journey?.station === 'delivery';
export const preparingRound = row => Number.isInteger(row.continuation?.execution_round) &&
  row.continuation.execution_round < row.continuation.round;
export const canReviseAtDecision = row => row.journey?.modify ?? (row.status === 'VERIFICATION_GAP');
export const canRequestPlan = row => row.ticket_team && row.status === 'VERIFICATION_GAP' && canReviseAtDecision(row);
export const directionQuestion = question => question?.requires_option === true ||
  (Number.isInteger(question?.step) && question.step > 0);
export const stepLabel = step => Number.isInteger(step) && step >= 0 ? '第 ' + (step + 1) + ' 步' : '';
export const pendingTicketSelection = receipt => Boolean(!receipt?.selected_by &&
  (receipt?.router_selection === true || receipt?.choices?.length));
export const needsModelConsent = row => row.needs_model_consent === true && !['PAUSED', 'STOPPED'].includes(row.status);
export const currentClarification = row => row.status === 'AWAITING_CLARIFICATION' &&
  String(row.question?.answer_status).toLowerCase() !== 'answered' && row.question?.question_id;
export const canExtendBudget = row => row.status === 'AUTHORIZED' &&
  (row.execution?.status || row.execution_status) === 'budget_exhausted' &&
  !row.execution?.paused && Number.isInteger(row.mandate_revision) && Boolean(row.mandate?.execution_profile);
export const requiredItems = items => (items || []).filter(item => item?.acceptance_role !== 'advisory');

export function projectGoalRow(row, { allowFreeText = true } = {}) {
  const view = row.journey || {};
  const preference = preferenceOf(row);
  const clarification = currentClarification(row);
  const phase = row.execution?.status || row.execution_status;
  const candidate = deliveriesOf(row).at(-1);
  const canReview = view.artifact_review && (!row.execution || candidate?.state === 'pending');
  const stopping = phase === 'stopping';
  let station = view.station || 'unknown', anchor = station === 'delivery' ? 'artifacts' : 'progress';
  let label = view.label || '待核对', reason = view.instruction, next = view.next;
  const sequence = candidate?.sequence || row.delivery_sequence;
  if (station === 'delivery' && sequence) label = 'v' + sequence + ' 已交付';
  const dispatchPhase = row.execution_phase || view.phase || row.execution?.goal_execution?.assignments?.findLast(a => a.state === 'dispatched')?.phase;
  if (station === 'flight' && phase === 'reviewing' && !Object.hasOwn(view, 'phase')) label = dispatchPhase === 'coordinate' ? '正在协调返工' : '正在独立核验';
  if (station === 'flight' && row.last_verified) reason = row.last_verified;
  if (station === 'flight' && phase === 'executing' && !Object.hasOwn(view, 'inner_repair_status') && canReadTechnicalReceipts(row)) {
    const assignment = row.execution?.goal_execution?.assignments?.at(-1);
    const repair = assignment?.inner_repairs?.at(-1);
    if (assignment?.state === 'dispatched' && ['repairing', 'rechecking'].includes(repair?.status)) {
      label = innerRepairStates[repair.status];
    }
  }
  let action = station === 'delivery' ? '查看交付' : station === 'flight' ? '看进度' : '查看工单';
  const uncertain = row.observation_stale || row.execution?.observation_stale ||
    row.execution?.runs?.some(run => run.state === 'unknown') ||
    row.execution?.goal_execution?.assignments?.some(attempt =>
      ['pending', 'dispatched'].includes(attempt.state) && attempt.transport === 'unknown');
  if (row.status === 'STOPPED') {
    label = stopping ? '正在取消' : '已取消';
    station = 'dock';
    reason = view.instruction || (stopping ? '等待本轮退出。' : '仍可查看工单记录和已交付文件。');
  } else if (uncertain) {
    station = 'unknown'; label = '待核对'; reason = '尚无可确认的本轮回执。'; action = '查看原因';
  } else if (stopping) {
    station = 'flight'; label = '正在停止'; reason = '等待本轮退出'; action = '看进度';
  } else if (needsModelConsent(row)) {
    station = 'decision'; anchor = 'decision'; label = '待授权读取原话';
    reason = '原话已登记在本机。请核对是否可交给本单团队。'; next = '同意后，团队会开始整理目标和验收条件。';
    action = '查看原话与授权';
  } else if (station === 'decision') {
    anchor = 'decision';
    if (preference && row.status !== 'PAUSED' && row.status !== 'STOPPED') {
      const direction = directionQuestion(preference);
      label = direction ? stepLabel(preference.step) + '待定方向' : '待选样例';
      reason = preference.prompt || reason;
      next = allowFreeText ? preference.next || (direction ? '选择修改方向，或写下希望保留和修改的内容。' : '选择一组，或写下希望保留和修改的内容。') :
        (direction ? '选择一个修改方向。' : '选择一组样例。');
      action = direction ? '查看修改方向' : '查看样例';
      if (proposalQuestion(preference)) {
        label = '待选方案'; action = '查看方案';
        next = '选一个适合你的方案，团队就会按这个方向做。';
      }
    } else if (clarification) {
      label = '待澄清'; reason = row.question.reason || row.question.question_text || reason;
      next = row.question.question_text; action = allowFreeText ? '回答澄清' : '查看待澄清事项';
    } else if (view.approve) {
      label = '待批准'; next = '核对交付、验收、权限与预算，再决定是否批准。'; action = '查看本版授权';
      if (row.ticket_team) {
        reason = '请确认这次要交付什么。';
        next = '批准后，团队会直接处理简单任务，或比较复杂任务的方案。';
      }
    } else if (row.status === 'AWAITING_APPROVAL' && view.pause) {
      label = '待暂停旧版'; next = '暂停旧执行，停稳后再批准新版。'; action = '查看本版授权';
    } else if (canExtendBudget(row)) {
      label = '待补预算';
      next = '核对当前额度，决定要追加的时间或角色轮次。'; action = '查看预算并决定';
    } else if (canReview) {
      const blindStatus = currentBlindStatus(row, candidate);
      if (blindStatus === 'awaiting_ballot') {
        anchor = 'blind-review'; label = '待盲评'; reason = '这版需要先完成匿名对照评价。';
        next = '逐例比较甲和乙，锁定这一版的评语。'; action = '查看匿名材料';
      } else if (blindStatus === 'locked') {
        anchor = 'artifacts'; label = '已锁票 · 待签收';
        next = '核对已锁定的评价和当前交付，再签收或退回。'; action = '查看待签收版本';
      } else if (blindRequired(row, candidate)) {
        station = 'unknown'; anchor = 'blind-review'; label = '匿名材料待核对';
        reason = '当前候选需要匿名评阅，正式材料就绪后会出现在原单。'; action = '查看材料状态';
      } else {
        anchor = 'artifacts'; label = sequence ? '交付 v' + sequence + ' · 待签收' : '待签收';
        if (!allowFreeText) reason = '核对当前候选的交付文件和验收结果。';
        next = allowFreeText ? '核对当前候选和验收结果，签收或退回。' : '核对通过后签收交付。'; action = '查看待签收版本';
      }
    } else if (allowFreeText && canRequestPlan(row)) {
      label = '待重新研判'; reason = '团队上次停在了验收条件。';
      next = '团队可以按原要求重新判断。你可以自己选方向，也可以交给团队。'; action = '回原单继续'; anchor = 'decision';
    } else if (canReviseAtDecision(row)) {
      label = view.label || '待补条件';
      if (allowFreeText) { anchor = 'revisions'; next = view.next || '补充可验证的条件或说明需要调整的要求。'; action = '查看并补充'; }
      else {
        station = 'unknown'; anchor = 'criteria';
        next = '本单仅支持查看验收条件与当前授权。'; action = '查看验收条件';
      }
    } else {
      station = 'unknown'; anchor = 'progress'; label = view.label || '待核对'; action = '查看原因';
    }
  }
  if (row.continuation?.round > 1 && station !== 'unknown') label = '第 ' + row.continuation.round + ' 轮 · ' + label;
  return {
    title: titleOf(row), id: row.id, station, anchor, label, reason, next, action, routerTeam: Boolean(row.ticket_team),
    at: (station === 'delivery' && row.delivery_at) || row.last_business_at || row.execution?.updated_at || row.updated_at || '',
    waitingSince: preference?.created_at || row.decision_since || row.question?.created_at || row.updated_at || '',
    due: preference?.due_at || row.decision_due_at || '',
  };
}

export function workflowSteps(row, model) {
  if (['unknown', 'dock'].includes(model.station) || ['PAUSED', 'STOPPED'].includes(row.status)) return null;
  const phase = row.execution_phase || row.journey?.phase;
  const status = row.execution?.status || row.execution_status;
  let current;
  if (model.station === 'delivery') current = 3;
  else if (['DRAFT', 'ASSESSING', 'AWAITING_APPROVAL', 'AWAITING_CLARIFICATION', 'VERIFICATION_GAP', 'NEEDS_ATTENTION'].includes(row.status)) current = 0;
  else if (row.status === 'AUTHORIZED') {
    if (status === 'awaiting_artifact_review') current = 3;
    else if (phase === 'review' || (!Object.hasOwn(row.journey || {}, 'phase') && !phase && status === 'reviewing')) current = 2;
    else current = 1;
  } else return null;
  const stages = el('ol', null, 'goal-workflow');
  const labels = row.ticket_team ? ['目标与授权', '团队执行', '独立验收', '交付与回执'] :
    ['接单与批准', '派工与推进', '独立核验', '签收与交付'];
  stages.setAttribute('aria-label', '工单所在环节');
  for (const [index, label] of labels.entries()) {
    const done = index < current;
    const active = index === current;
    const item = el('li', null, done ? 'is-done' : active ? 'is-current' : 'is-pending');
    const stepDot = el('span', done ? '✓' : String(index + 1), 'goal-workflow-dot');
    stepDot.setAttribute('aria-hidden', 'true');
    const title = el('span', label, 'goal-workflow-label');
    item.append(stepDot, title);
    if (active) { item.setAttribute('aria-current', 'step'); item.append(el('small', '当前')); }
    stages.append(item);
  }
  return stages;
}

export function sortQueue(rows, station) {
  return [...rows].sort((a, b) => station === 'decision'
    ? (a.due || '\uffff').localeCompare(b.due || '\uffff') ||
      a.waitingSince.localeCompare(b.waitingSince) || a.id.localeCompare(b.id)
    : b.at.localeCompare(a.at) || a.id.localeCompare(b.id));
}

export function projectTeamHandoffs(row) {
  if (!canReadTechnicalReceipts(row)) return [];
  const flow = row.execution?.goal_execution || {};
  const assignments = flow.assignments || [];
  const accepted = new Set((flow.decisions || []).filter(record => record.kind === 'checkpoint_saved')
    .map(record => record.assignment));
  const checked = new Map(assignments.filter(assignment => accepted.has(assignment.id)).flatMap(assignment => {
    const evidence = assignment.report?.handoff_verification?.verification;
    return evidence?.passed === true ? [[assignment.step + ':' + evidence.before_sha256, evidence]] : [];
  }));
  return assignments.flatMap(assignment => {
    const handoff = assignment.report?.team_handoff;
    return handoff ? [{
      id: assignment.id, step: stepLabel(assignment.step), run: assignment.run,
      comparison: handoff.comparison?.summary, review: handoff.draft_review?.summary,
      instruction: handoff.instruction?.summary, retain: handoff.instruction?.retain,
      verify: handoff.instruction?.verify, draft: handoff.draft_sha256,
      observations: handoff.draft_review?.observations,
      checked: checked.get(assignment.step + ':' + handoff.draft_sha256),
    }] : [];
  }).reverse();
}

export function preferenceDirectionConflict(option, text) {
  return option?.mode === 'keep' && text.trim() ? '沿用现稿请清空意见。有补充意见时请选择可修改的方向。' : '';
}

export function ordinaryHomeList(tasks, decisions) {
  const inDecisions = new Set(decisions.map(row => row.id));
  return tasks.filter(task => !inDecisions.has(task.id));
}

export function projectFormalOrdinaryDecisions(tasks, queueFor, canAnswerApproval, nextAction) {
  const reasons = {
    created: ['待开始', '工单已保存，尚未开始规划。'],
    blocked: ['受阻', '本轮遇到阻塞，等待处理。'],
    budget_exhausted: ['预算已用完', '本单执行额度已用完。'],
    paused: ['已暂停', '本单已暂停。'],
  };
  return tasks.flatMap(task => {
    if (queueFor(task) !== 'attention') return [];
    const row = { key: 'ordinary:' + task.id, id: task.id, title: task.name, station: 'decision', next: nextAction(task) };
    const approval = task.cards.find(card => card.state === 'open' && canAnswerApproval(task, card));
    if (approval) {
      return [{
        ...row, label: approval.title || '待审批', reason: approval.text || approval.title,
        action: '查看原单审批', panel: 'plan', anchor: 'approval',
      }];
    }
    if (task.revision_pending) {
      return [{
        ...row, label: '待处理修改请求',
        reason: task.revision_pending.error || '修改流程正在等待恢复。',
        next: '查看修改记录，按当前状态重试或继续处理。',
        action: '查看修改记录', panel: 'changes', anchor: 'changes',
      }];
    }
    const state = task.paused ? 'paused' : task.status;
    if (!Object.hasOwn(reasons, state)) return [];
    const research = task.workflow === 'research';
    const [label, reason] = reasons[state];
    return [{
      ...row, label: task.status_label || label, reason: task.error || reason,
      next: research ? '查看研究受阻原因和已有报告，再决定是否继续追问。' : row.next,
      action: '查看原单', panel: 'overview', anchor: research ? 'research-follow' : 'actions',
    }];
  });
}
