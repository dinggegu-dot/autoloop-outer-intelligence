// 团队工单详情分区渲染器：授权范围、预算、方向/澄清/签收表单、进度、返修、成果与决定记录。

import { mountArtifactDiffViewer } from './artifact_diff.js';
import {
  blindLocked,
  blindRequired,
  canReadTechnicalReceipts,
  currentBlindStatus,
  isBlindTicket,
  deliveriesOf,
  sameBlindCandidate,
} from './blind_visibility.js';
import { displayBlindHistory, displayBlindReview } from './blind_review.js';
import { mountDecisionBoard } from './decision_board.js';
import { button, copy, details, el, renderValue, textList, time } from './dom_helpers.js';
import {
  downloadFile,
  mountDraftPreview,
  previewTextFile,
  showAdvisor,
  showDirection,
  stagedPreferenceKey,
} from './draft_preview.js';
import { mountLocalRefPicker } from './local_refs.js';
import { formatElapsedSeconds } from './sse_client.js';
import { ANTIGRAVITY_RUNTIME, agentLabel } from './team_defaults.js';
import {
  assignmentStates,
  canContinue,
  currentClarification,
  directionQuestion,
  effortLabels,
  innerRepairStates,
  phases,
  preferenceDirectionConflict,
  preferenceOf,
  preparingRound,
  projectTeamHandoffs,
  proposalQuestion,
  requiredItems,
  roleLabels,
  stepLabel,
  stepStates,
  teamReviewModes,
} from './ticket_projection.js';

export function parseClarificationOptions(rawOptions) {
  return (rawOptions || []).slice(0, 6).flatMap((choice, index) => {
    if (choice && typeof choice === 'object') {
      const label = String(choice.label || choice.title || choice.value || '').trim();
      if (!label) return [];
      return [{
        id: String(choice.id || 'opt-' + (index + 1)),
        label,
        description: String(choice.description || choice.text || '').trim(),
        recommended: Boolean(choice.recommended),
        value: String(choice.value || label).trim(),
      }];
    }
    const raw = String(choice ?? '').trim();
    if (!raw) return [];
    const recommended = /[（(]\s*推荐\s*[）)]|^\s*推荐[：:]/.test(raw);
    const cleaned = raw.replace(/^\s*推荐[：:]\s*/, '').replace(/[（(]\s*推荐\s*[）)]/g, '').trim();
    const parts = cleaned.split(/\s*(?:[：:]|\s-\s|\s—\s)\s*/);
    const label = parts[0]?.trim() || cleaned;
    const description = parts.length > 1 ? parts.slice(1).join('：').trim() : '';
    return [{ id: 'opt-' + (index + 1), label, description, recommended, value: raw }];
  });
}

function authorizedPrUrl(authorization) {
  const { repo, number } = authorization || {};
  if (typeof repo !== 'string' || !/^[A-Za-z0-9-]+\/[A-Za-z0-9_.-]+$/.test(repo) ||
      repo.split('/').some(part => part === '.' || part === '..') || !Number.isSafeInteger(number) || number < 1) return '';
  return `https://github.com/${repo}/pull/${number}`;
}

export function buildCodexAuditPrompt(delivery, row = null) {
  const prUrl = authorizedPrUrl(delivery?.authorization);
  const auth = delivery?.authorization;
  if (!prUrl || typeof auth.head !== 'string' || !/^[a-f0-9]{40}$/.test(auth.head)) return '';
  const { repo, number, head } = auth;
  const rawBranch = delivery.branch;
  const branch = typeof rawBranch === 'string' && /^[A-Za-z0-9][A-Za-z0-9_./-]{0,179}$/.test(rawBranch) &&
    rawBranch.split('/').every(part => part && part !== '.' && part !== '..') ? rawBranch : '';
  const lines = [
    `请审计已推送到 GitHub 的开发工单代码并修复发现的缺陷：`,
    `- 仓库：${repo}`,
    `- PR：#${number} (${prUrl})`,
    branch ? `- 分支：${branch}` : '',
    `- 已推送 SHA：${head}`,
    /^wb-[a-f0-9]{32}$/.test(row?.id) ? `- 对应工作台工单：${row.id}` : '',
    '审计要求：',
    '1. 核对改动是否严格符合本单目标与验收契约，排查前端竞态、安全边界与权限漏洞；',
    '2. 运行本地回归测试与仓库隐私检查（scripts/check.py、scripts/check_repository.py）；',
    '3. 直接提交最小可回退修复，并列出审计结论与复验命令。',
  ].filter(Boolean);
  return lines.join('\n');
}

export function createTicketSectionRenderers({
  config,
  request,
  call,
  callHistory,
  formalModelInputConsent,
  supportsExperiments,
  requiresModelConsent,
  canSendText,
  getDraft,
  getConnected,
  getCommandInFlight,
  getFocused,
  isCurrentBoardView,
  getSection,
  getStreamConnected = () => false,
  actionStatus,
  writeButton,
  approveAction,
  askModelInputConsent,
  perform,
  invalidateDirection,
}) {
  const supplementSelections = new Map();
  let currentSupplementPicker = null;
  let currentBoard = null;
  let boardSession = '';

  function input(label, draft, key, id, options = {}) {
    const group = el('label', label);
    const field = el('textarea');
    field.id = id;
    field.rows = 3;
    field.maxLength = options.maxLength || 6000;
    field.value = draft.data[key] || '';
    field.required = Boolean(options.required);
    field.oninput = () => draft.save({ [key]: field.value });
    group.append(field);
    return { group, field };
  }

  function draftVersion(parent, label, digest) {
    parent.append(el('h4', label), el('code', digest, 'goal-muted'));
  }

  function scope(row, open = false) {
    const box = details('目标与授权', 'scope', open);
    box.id = 'goal-section-scope';
    const goal = row.goal_contract || {}, accept = row.acceptance_contract || {}, terms = row.approval_terms || {};
    copy(box, '你的原话', row.original_request?.goal || row.original_request?.text);
    copy(box, '目标', goal.goal_statement || row.summary);
    copy(box, '登记的完成标准', row.original_request?.acceptance || row.workbench_acceptance || row.workbench_request?.acceptance);
    const fields = { deliverables: '交付物', required_capabilities: '必需能力', nonfunctional_requirements: '质量要求', design_conditions: '制作时要考虑的条件', constraints: '执行限制', assumptions: '假设', out_of_scope: '范围外' };
    for (const [field, label] of Object.entries(fields)) textList(box, label, requiredItems(goal[field]));
    const suggestions = Object.keys(fields).flatMap(key => (goal[key] || []).filter(item => item?.acceptance_role === 'advisory'));
    if (goal.preferences?.length || suggestions.length) {
      const optional = details('偏好与团队建议', 'advisory-preferences');
      const notes = new Map((accept.preference_notes || []).map(item => [item.requirement_id, item.reason]));
      textList(optional, '尽量满足', goal.preferences?.map(item => [renderValue(item), notes.get(item.requirement_id)].filter(Boolean).join(' · ')));
      textList(optional, '团队建议', suggestions);
      box.append(optional);
    }
    if (row.ticket_team && goal.withdrawn_requirements?.length) {
      const withdrawn = details('已撤回的模型建议', 'withdrawn-requirements');
      textList(withdrawn, null, goal.withdrawn_requirements.map(item => item.description));
      box.append(withdrawn);
    }
    const criteria = el('div');
    criteria.id = 'goal-section-criteria';
    box.append(criteria);
    textList(criteria, '机器验收', accept.criteria?.filter(item => item.verifier_id !== 'human-review').map(item =>
      [item.description, [item.verifier_id, item.verifier_version].filter(Boolean).join(' '), '预期 ' + renderValue(item.expected_result)].filter(Boolean).join(' · ')));
    textList(criteria, '本人验收', accept.human_review_requirements);
    textList(criteria, '验收缺口', accept.verification_gaps);
    const budget = el('div');
    budget.id = 'goal-section-budget';
    box.append(budget);
    const mandate = open ? terms : (row.mandate || terms);
    copy(budget, '允许范围', Array.isArray(mandate.scope) ? mandate.scope.map(renderValue).join('\n') : mandate.scope);
    textList(budget, '禁止操作', mandate.forbidden_operations);
    if (Number.isFinite(mandate.budget_seconds)) copy(budget, '执行时间上限', mandate.budget_seconds + ' 秒');
    if (!mandate.execution_profile && mandate.execution_model) copy(budget, '执行模型', mandate.execution_model);
    const review = Object.hasOwn(teamReviewModes, mandate.team_review_mode) && teamReviewModes[mandate.team_review_mode];
    if (review) copy(budget, '团队审稿', [review.label, review.scope].join('\n'));
    const profile = mandate.execution_profile;
    if (profile?.roles) {
      textList(budget, '小队配置', Object.entries(profile.roles).map(([role, model]) => {
        const runtime = profile.role_runtimes?.[role] || profile.runtime;
        const strength = role === 'lead' && profile.efforts && profile.comparison_lead_effort !== profile.efforts.lead
          ? '常规' + (effortLabels[profile.efforts.lead] || profile.efforts.lead) + '，比选' + (effortLabels[profile.comparison_lead_effort] || profile.comparison_lead_effort)
          : (effortLabels[profile.efforts?.[role]] || profile.efforts?.[role]);
        return [roleLabels[role] || role, agentLabel(runtime), model, strength].filter(Boolean).join(' · ');
      }));
      if (profile.max_roles_per_assignment) copy(budget, '每次派工角色轮次上限', String(profile.max_roles_per_assignment));
      if (profile.max_roles_per_ticket) copy(budget, '整单角色轮次上限', String(mandate.team_role_limit ?? profile.max_roles_per_ticket));
    }
    return box;
  }

  function budgetDecision(row, parent) {
    const mandate = row.mandate, execution = row.execution;
    const currentMinutes = mandate.budget_seconds / 60;
    const currentRoles = mandate.team_role_limit ?? mandate.execution_profile.max_roles_per_ticket;
    const draft = getDraft(row.id + '/budget/' + row.revision + '/' + row.mandate_revision);
    const box = details('查看预算并决定', 'extend-budget', true);
    const usage = el('p', '当前授权 v' + row.mandate_revision + ' · ' + currentMinutes + ' 分钟 · ' + currentRoles + ' 个角色轮次');
    const elapsed = execution.elapsed_seconds;
    const roleCount = execution.team_roles_used ?? (canReadTechnicalReceipts(row) ? execution.team_activity?.length : null);
    box.append(usage);
    const used = [
      Number.isFinite(elapsed) ? '已用 ' + (elapsed / 60).toFixed(1) + ' 分钟' : '',
      Number.isInteger(roleCount) ? '已登记 ' + roleCount + ' 个角色轮次' : '',
    ].filter(Boolean);
    if (used.length) box.append(el('p', used.join(' · '), 'goal-muted'));
    function selectAmount(title, key, choices, unit) {
      const group = el('label', title), selector = el('select');
      selector.id = 'goal-budget-' + key;
      for (const value of choices) {
        const option = el('option', value ? '追加 ' + value + ' ' + unit : '保持当前额度');
        option.value = String(value);
        selector.append(option);
      }
      selector.value = String(draft.data[key] || 0);
      group.append(selector);
      box.append(group);
      return selector;
    }
    const minutes = selectAmount('执行时间', 'minutes', [0, 15, 30, 60], '分钟');
    const roles = selectAmount('角色轮次', 'roles', [0, 5, 10], '轮');
    const total = el('p');
    total.setAttribute('aria-live', 'polite');
    box.append(total);
    const feedback = actionStatus(box);
    const submit = writeButton('查看并确认追加', 'goal-extend-budget', () => {
      const additional_minutes = Number(minutes.value), additional_roles = Number(roles.value);
      if (!additional_minutes && !additional_roles) return;
      approveAction('确认追加本单预算', total.textContent + '。确认后，系统将按新额度从当前进度续办。', '确认追加',
        () => perform(row, 'extend_team_budget', { mandate_revision: row.mandate_revision, additional_minutes, additional_roles },
          feedback, '新增额度已批准，续办已登记。', draft), '暂不追加');
    }, true);
    const sync = () => {
      const minutesValue = Number(minutes.value), roleValue = Number(roles.value);
      draft.save({ minutes: minutesValue, roles: roleValue });
      total.textContent = '追加后共 ' + (currentMinutes + minutesValue) + ' 分钟、' + (currentRoles + roleValue) + ' 个角色轮次';
      submit.dataset.requiresSelection = String(!(minutesValue || roleValue));
      submit.disabled = !getConnected() || getCommandInFlight() || submit.dataset.requiresSelection === 'true';
    };
    minutes.onchange = roles.onchange = sync;
    box.append(submit);
    sync();
    parent.append(box);
  }

  function preferenceForm(row, q, parent, currentDirection = null) {
    const previewKey = stagedPreferenceKey(row, q);
    const draft = getDraft(previewKey || row.id + '/preference/' + q.id + '/' + q.revision);
    const fieldset = el('fieldset');
    const allowFreeText = canSendText(row);
    const direction = directionQuestion(q), proposal = proposalQuestion(q);
    const options = q.options || [];
    const recommendation = proposal && options.find(option => option.id === q.recommended_option_id);
    const evidence = proposal && previewKey ? details('回看初稿和顾问意见', 'proposal-evidence') : null;
    const digest = q.draft_sha256 || q.candidate_digest;
    const scopes = new Map();
    if (previewKey) {
      const advice = el('div', null, 'goal-draft-advice');
      mountDraftPreview(evidence || parent, row, q, (manifest, openFile) => {
        showAdvisor(advice, manifest.advisor, openFile);
        for (const item of manifest.directions || []) {
          const option = scopes.get(item.option_id);
          if (option && proposal) {
            const changes = details('查看具体改动', 'proposal-changes-' + item.option_id);
            showDirection(changes, item);
            option.append(changes);
          } else if (option) showDirection(option, item);
        }
      }, status => invalidateDirection(currentDirection, q, status), config);
      (evidence || parent).append(advice);
    } else if (!proposal && direction && digest) draftVersion(parent, stepLabel(q.step) + '初稿版本', digest);
    fieldset.append(el('legend', proposal ? '你想采用哪个方案？' : direction ? '选择' + stepLabel(q.step) + '的修改方向' : '选择一组样例'));
    const cards = el('div', null, proposal ? 'goal-proposal-cards' : 'goal-choices');
    fieldset.append(cards);
    for (const option of options) {
      const label = el('label', null, previewKey ? 'goal-direction-label' : 'goal-option');
      const radio = el('input');
      radio.type = 'radio';
      radio.name = 'goal-option';
      radio.value = option.id;
      radio.checked = draft.data.option_id === option.id;
      radio.id = 'goal-option-' + option.id;
      radio.onchange = () => { draft.save({ option_id: radio.value }); feedback.textContent = ''; };
      const itemCopy = el('span');
      itemCopy.append(el('strong', option.label));
      if (recommendation === option) itemCopy.append(el('small', '团队推荐', 'goal-proposal-badge'));
      if (option.text) itemCopy.append(el('span', option.text, 'goal-sample-text'));
      label.append(radio, itemCopy);
      if (previewKey) {
        const card = el('div', null, 'goal-option goal-direction');
        card.append(label);
        cards.append(card);
        scopes.set(option.id, card);
      } else cards.append(label);
    }
    const { group, field } = input(proposal ? '还有什么想调整？（选填）' : '希望保留或修改什么？', draft, 'text', 'goal-preference-text', { maxLength: 2000 });
    parent.append(fieldset);
    if (allowFreeText) {
      if (proposal) {
        const notes = details('给方案补一句话', 'proposal-note', Boolean(field.value));
        notes.append(group);
        parent.append(notes);
      } else parent.append(group);
    }
    const feedback = actionStatus(parent);
    field.addEventListener('input', () => { feedback.textContent = ''; });
    const submitChoice = option => {
      const option_id = option?.id;
      const text = !allowFreeText || (requiresModelConsent(row) && !field.value.trim()) ? '' : field.value;
      const conflict = preferenceDirectionConflict(option, text);
      if (conflict) { feedback.textContent = conflict; field.focus(); return; }
      if (!option_id && (q.requires_option || !text.trim())) {
        if (q.requires_option || !allowFreeText) {
          feedback.textContent = (proposal ? '请先选一个方案。' : direction ? '请先选择一个修改方向。' : '请先选择一组样例。') +
            (allowFreeText ? '你也可以补充意见。' : '');
          fieldset.querySelector('input')?.focus();
        } else {
          feedback.textContent = direction ? '请选择一个方向，或写下你的意见。' : '请选择一组样例，或写下你的意见。';
          field.focus();
        }
        return;
      }
      const submit = (consent = {}) => perform(currentDirection?.row || row, 'answer_preference', {
        question_id: q.id, question_revision: q.revision, candidate_digest: q.candidate_digest,
        answer: { option_id, text }, ...consent,
      }, feedback, '选择已记录，正在刷新原单。', draft);
      if (requiresModelConsent(row) && text) {
        askModelInputConsent(row, '你的意见会用于继续处理这张工单。', '同意并提交', submit);
      } else submit();
    };
    const actions = el('div', null, 'goal-actions');
    actions.append(writeButton(proposal ? '按所选方案继续' : direction ? '提交修改方向' : '提交选择', 'goal-submit-preference',
      () => submitChoice(options.find(item => item.id === draft.data.option_id)), true));
    if (recommendation) actions.append(writeButton('采用团队推荐', 'goal-use-recommendation', () => submitChoice(recommendation)));
    parent.append(actions);
    if (evidence) parent.append(evidence);
  }

  function authorizeIntake(row, parent) {
    const original = row.original_request?.text || row.original_request?.goal;
    if (!original) {
      parent.append(el('p', '暂时无法读取原话。请重新打开原单后再核对。', 'goal-muted'));
      return;
    }
    copy(parent, '原话', original);
    const acceptance = row.original_request?.acceptance;
    copy(parent, '登记的完成标准', acceptance);
    const scopeText = acceptance ? '团队会读取本单原话和登记的完成标准。执行前仍需在原单批准。' :
      '团队会使用本单原话整理目标和验收条件。执行前仍需在原单批准。';
    parent.append(el('p', scopeText, 'goal-muted'));
    const feedback = actionStatus(parent);
    parent.append(writeButton('允许把本单原话交给团队', 'goal-authorize-model-input', () => {
      approveAction('允许把本单原话交给团队？', scopeText, '确认交给团队',
        () => perform(row, 'authorize_model_input', { allow_model_input: true }, feedback, '本次授权已登记。'));
    }, true));
  }

  function clarificationForm(row, parent) {
    const q = row.question, draft = getDraft(row.id + '/clarification/' + q.question_id + '/' + row.revision);
    const feedback = actionStatus(parent);
    const submit = text => {
      const send = (consent = {}) => perform(row, 'submit', { text, question_id: q.question_id, ...consent }, feedback, '澄清回复已登记。', draft);
      if (requiresModelConsent(row)) {
        askModelInputConsent(row, '这条澄清答复会用于补齐原单条件。', '同意并提交', send);
      } else send();
    };
    if (currentClarification(row) && canSendText(row) && row.allow_model_input === true &&
        !row.needs_model_consent && !isBlindTicket(row)) {
      const boardHost = el('div', null, 'goal-decision-board-host');
      parent.append(boardHost);
      const key = JSON.stringify([row.id, row.revision, q.question_id]);
      if (currentBoard?.key !== key) currentBoard = { key, round: 1 };
      const state = currentBoard;
      const current = () => boardHost.isConnected && currentBoard === state && isCurrentBoardView(row);
      let busy = false;
      async function runBoard(command, payload, accept) {
        if (busy || !current()) return;
        busy = true;
        const controls = [...boardHost.querySelectorAll('button'), ...boardHost.querySelectorAll('input')];
        controls.forEach(node => { node.disabled = true; });
        try {
          boardSession ||= Array.from(crypto.getRandomValues(new Uint8Array(16)),
            byte => byte.toString(16).padStart(2, '0')).join('');
          const result = await call(command, { ...payload, board_session: boardSession });
          if (!current()) return;
          accept(result);
          feedback.textContent = '';
          drawBoard();
        } catch (error) {
          if (current()) feedback.textContent = error.message || '决策板暂时不可用，可重试或在下方答复。';
        } finally {
          busy = false;
          controls.forEach(node => { node.disabled = false; });
        }
      }
      function generate() {
        return runBoard('decision_board', { ticket_id: row.id, revision: row.revision, round_index: state.round }, result => {
          if (result.board?.ticket_id !== row.id || result.board.ticket_revision !== row.revision ||
              result.board.round_index !== state.round) throw Error('决策板与当前工单版本不符。');
          state.board = result.board;
          state.dag = result.dag;
          state.saved = {};
        });
      }
      function drawBoard() {
        boardHost.replaceChildren();
        if (state.answer) {
          copy(boardHost, '待提交的澄清答复', state.answer);
          boardHost.append(writeButton('核对接收方并提交这份答复', 'goal-board-send-answer', () => {
            if (!current()) return;
            const text = state.answer;
            askModelInputConsent(row, '这份澄清答复将发送给本单的模型接收方。', '同意并提交',
              consent => {
                if (current() && state.answer === text) {
                  return perform(row, 'submit', { text, question_id: q.question_id, ...consent }, feedback, '澄清回复已登记。', draft);
                }
              });
          }, true));
        } else if (state.board) {
          mountDecisionBoard({
            container: boardHost, board: state.board, dag: state.dag, saved: state.saved,
            onChange: saved => { if (current()) state.saved = saved; },
            onSubmit: payload => runBoard('decision_board_submit', payload, result => {
              if (result.next_round_index === 2 && state.round === 1) {
                state.round = 2;
                state.board = null;
                return;
              }
              const confirmed = result.confirmed;
              if (confirmed?.board_id !== state.board.board_id || confirmed.ticket_id !== row.id ||
                  confirmed.ticket_revision !== row.revision || !confirmed.formatted_clarification_text) {
                throw Error('请重新整理这张工单的澄清答复。');
              }
              state.answer = confirmed.formatted_clarification_text;
            }),
          });
        } else {
          const launchCard = el('div', null, 'goal-board-launch-card');
          const launchCopy = el('div', null, 'goal-board-launch-copy');
          launchCopy.append(
            el('strong', '前置确认决策板'),
            el('small', '根据已授权的原话和验收条件在本机整理，每轮最多 4 题。发送前可核对接收方。', 'goal-muted'),
          );
          launchCard.append(
            launchCopy,
            writeButton(state.round === 1 ? '在本机整理澄清选项' : '继续整理第二轮选项',
              'goal-generate-decision-board', generate, true),
          );
          boardHost.append(launchCard);
        }
        if (state.board || state.answer || state.round === 2) {
          boardHost.append(button('重新整理', () => {
            if (busy || !current()) return;
            Object.assign(state, { round: 1, answer: '', board: null, saved: {} });
            drawBoard();
          }, 'quiet'));
        }
      }
      drawBoard();
    }
    const parsedOptions = parseClarificationOptions(q.options);
    let selectedOption = draft.data.selectedOption || '';
    if (parsedOptions.length) {
      const fieldset = el('fieldset', null, 'goal-clarify-cards');
      fieldset.append(el('legend', '点选答复（也可在下方补充说明）'));
      const cards = el('div', null, 'goal-choices');
      for (const [index, opt] of parsedOptions.entries()) {
        const card = el('div', null, 'goal-option goal-clarify-card' + (opt.recommended ? ' is-recommended' : ''));
        const label = el('label', null, 'goal-clarify-label');
        const radio = el('input');
        radio.type = 'radio';
        radio.name = 'goal-clarify-choice-' + q.question_id;
        radio.value = opt.value;
        radio.id = 'goal-clarify-radio-' + index;
        radio.checked = selectedOption === opt.value;
        radio.onchange = () => {
          selectedOption = opt.value;
          draft.save({ selectedOption });
          feedback.textContent = '';
        };
        const copyBox = el('span', null, 'goal-clarify-copy');
        const titleRow = el('span', null, 'goal-clarify-title-row');
        titleRow.append(el('strong', opt.label));
        if (opt.recommended) titleRow.append(el('small', '推荐', 'goal-proposal-badge'));
        copyBox.append(titleRow);
        if (opt.description) copyBox.append(el('span', opt.description, 'goal-sample-text'));
        label.append(radio, copyBox);
        const quickBtn = writeButton('直接采用', 'goal-clarification-option-' + index, () => submit(opt.value), opt.recommended || index === 0);
        quickBtn.classList.add('goal-clarify-quick');
        card.append(label, quickBtn);
        cards.append(card);
      }
      fieldset.append(cards);
      parent.append(fieldset);
    }
    const materials = (row.subscription?.entries || []).filter(item => item.allow_model_input === true && item.text);
    if (row.ticket_team && materials.length) {
      const saved = details('用原单已有的补充回答', 'clarification-materials');
      for (const item of materials) {
        const entry = el('article', null, 'goal-router-feedback');
        entry.append(el('p', item.text, 'goal-copy-block'),
          writeButton('用这条补充答复', 'goal-answer-with-' + item.event_id, () => submit(item.text)));
        saved.append(entry);
      }
      parent.append(saved);
    }
    const { group, field } = input(parsedOptions.length ? '补充说明或其他答复（选填）' : '补充关键条件', draft, 'text', 'goal-clarification-text');
    parent.append(group, writeButton('提交澄清', 'goal-submit-clarification', () => {
      const note = field.value.trim();
      const chosen = selectedOption.trim();
      if (!chosen && !note) { feedback.textContent = parsedOptions.length ? '请先点选一个选项或填写说明。' : '请填写澄清内容。'; field.focus(); return; }
      const combined = chosen && note ? `${chosen}\n补充说明：${note}` : (chosen || note);
      submit(combined);
    }, !parsedOptions.length));
  }

  function requestTeamPlan(row, parent) {
    const feedback = actionStatus(parent);
    const actions = el('div', null, 'goal-actions');
    const send = (direction_owner, description) => {
      const submit = consent => perform(row, 'submit', { intent: 'proposal', direction_owner, ...consent }, feedback, '已记录方案选择，团队正在整理本单。', null, 'progress');
      askModelInputConsent(row, '团队会重新查看这张单已获准使用的要求。', '同意并继续', submit, description);
    };
    actions.append(
      writeButton('先给我方案', 'goal-request-team-plan', () => send('owner', '比较后由我选择方案'), true),
      writeButton('让团队选方案', 'goal-delegate-team-plan', () => send('team', '比较后由团队采用推荐方案')),
    );
    parent.append(actions);
  }

  function approval(row, parent) {
    const draft = getDraft(row.id + '/approval/' + row.revision);
    const contract = scope(row, true);
    if (row.ticket_team) {
      const goal = row.goal_contract || {}, terms = row.approval_terms || {};
      const deliverables = requiredItems(goal.deliverables);
      if (deliverables.length) textList(parent, '这次会交付', deliverables);
      else copy(parent, '这次会交付', goal.goal_statement || row.summary);
      if (Number.isFinite(terms.budget_seconds)) parent.append(el('p', '本次最多执行 ' + Math.ceil(terms.budget_seconds / 60) + ' 分钟。', 'goal-muted'));
      contract.open = false;
      contract.firstElementChild.textContent = '查看权限、预算与验收明细';
    }
    parent.append(contract);
    const signoff = el('input');
    signoff.type = 'checkbox';
    signoff.id = 'goal-signoff';
    const required = Boolean(row.acceptance_contract?.human_review_requirements?.length);
    signoff.checked = required || Boolean(draft.data.signoff);
    signoff.disabled = required;
    signoff.onchange = () => draft.save({ signoff: signoff.checked });
    const label = el('label', null, 'goal-optional-signoff');
    label.append(signoff, el('span', required ? '本版包含本人验收条款，机器验收通过后需要签收' : '机器验收通过后由我签收交付'));
    parent.append(label);
    const feedback = actionStatus(parent);
    parent.append(writeButton(row.ticket_team ? '确认并交给团队' : '批准本版目标与验收', 'goal-approve', () => {
      const require_signoff = signoff.checked;
      approveAction('批准目标与验收', [
        '目标 v' + row.goal_revision + ' · 验收 v' + row.acceptance_revision,
        require_signoff ? '机器验收通过后会请你签收。' : '机器验收与归档通过后会交付。',
        '确认后，系统按这一版的权限和预算登记执行。',
      ].join('\n'), '确认批准', () => perform(row, 'approve', { require_signoff }, feedback, '本版授权已保存。', draft));
    }, true));
  }

  function displayTeamHandoffs(row, parent) {
    const records = projectTeamHandoffs(row);
    if (!records.length) return;
    const section = el('section', null, 'goal-inner-repairs');
    const heading = el('h3', '双方案与初稿审阅');
    heading.id = 'goal-team-handoffs-title';
    section.setAttribute('aria-labelledby', heading.id);
    section.append(heading);
    for (const [index, record] of records.entries()) {
      const label = [record.step, record.run == null ? '' : 'Run ' + record.run].filter(Boolean).join(' · ');
      const box = details(label || '审稿记录', 'team-handoff-' + record.id, index === 0);
      const plans = (row.execution?.team_activity || []).filter(entry => entry.assignment === record.id &&
        ['lead_plan', 'advisor_plan'].includes(entry.purpose) && entry.summary);
      if (plans.length) {
        const versions = details('查看双方原方案', 'team-plans-' + record.id);
        const columns = el('div', null, 'goal-plans');
        for (const plan of plans) {
          const part = el('section');
          copy(part, plan.purpose === 'lead_plan' ? '负责人方案' : '只读顾问的独立方案', plan.summary);
          columns.append(part);
        }
        versions.append(columns);
        box.append(versions);
      }
      copy(box, '负责人比较方案与取舍', record.comparison);
      if (record.draft) draftVersion(box, '审稿所见的初稿版本', record.draft);
      copy(box, '只读顾问看稿意见', record.review);
      textList(box, '顾问核对的原文与问题', record.observations?.map(item =>
        [item.path, item.excerpt && '「' + item.excerpt + '」', item.issue].filter(Boolean).join(' · ')));
      copy(box, '负责人给执行者的修改清单', record.instruction);
      textList(box, '需要保留', record.retain);
      textList(box, '需要复查', record.verify);
      if (record.checked) {
        draftVersion(box, '实际交回的候选版本', record.checked.artifact_sha256);
        textList(box, '已核对的改动文件', record.checked.changed_files);
        textList(box, '已核对保留', record.checked.retained.map(item =>
          item.excerpt ? item.path + ' · 「' + item.excerpt + '」' : item.path + ' · 原样保留'));
      }
      section.append(box);
    }
    parent.append(section);
  }

  function displayInnerRepairs(row, parent) {
    if (!canReadTechnicalReceipts(row)) return;
    const execution = row.execution;
    const records = (execution?.goal_execution?.assignments || []).flatMap(assignment =>
      (assignment.inner_repairs || []).map((repair, index) => ({ assignment, repair, index }))).reverse();
    if (!records.length) return;
    const section = el('section', null, 'goal-inner-repairs');
    const heading = el('h3', '返修与复验');
    heading.id = 'goal-inner-repairs-title';
    section.setAttribute('aria-labelledby', heading.id);
    section.append(heading);
    for (const [order, { assignment, repair, index }] of records.entries()) {
      const step = assignment.version === execution.version ? execution.plan?.steps?.[assignment.step] : null;
      const id = 'inner-repair-' + assignment.id + '-' + index;
      const status = innerRepairStates[repair.status] || '待核对';
      const box = details([step?.title || step?.objective, status].filter(Boolean).join(' · '), id, order === 0);
      box.children[0].id = 'goal-' + id;
      copy(box, repair.found_by === 'reviewer' ? '独立复核发现的问题' : '负责人发现的问题', repair.issue);
      textList(box, '本轮保留', repair.retain);
      copy(box, '执行者改了什么', repair.changes);
      textList(box, '改动文件', repair.changed_files);
      textList(box, '新版怎么验', repair.checks);
      textList(box, repair.verification ? '本机实际复验' : '负责人实际复查', repair.review_checks);
      const reviewLabel = repair.status === 'blocked' ? '阻塞原因' :
        ['waiting', 'waiting_review'].includes(repair.status) ? '续办安排' : '负责人复验结论';
      copy(box, reviewLabel, repair.review);
      if (repair.before_sha256 || repair.after_sha256) {
        const versions = details('候选版本摘要 SHA-256', id + '-versions');
        versions.append(el('p', '这里记录整个候选文件清单的摘要。单个文件的摘要在下载处显示。', 'goal-muted'));
        versions.children[0].id = 'goal-' + id + '-versions';
        for (const [label, digest] of [['返修前候选', repair.before_sha256], ['返修后候选', repair.after_sha256]]) {
          if (digest) versions.append(el('h4', label), el('code', digest));
        }
        box.append(versions);
      }
      section.append(box);
    }
    parent.append(section);
  }

  function displayLiveActivityBanner(row, parent, showTechnicalReceipts) {
    const live = row.live_activity || row.execution?.live_activity;
    if (!live || (!live.active && !live.latest_check)) return;
    const banner = el('section', null, 'goal-live-banner' + (live.active ? ' is-running' : ' is-idle'));
    banner.id = 'goal-live-activity';
    const top = el('div', null, 'goal-live-top');
    const dot = el('span', '', 'goal-live-dot');
    dot.setAttribute('aria-hidden', 'true');
    const phaseText = phases[live.phase] || (live.active ? '推进中' : '已暂停');
    const roleText = live.blind_redacted || !showTechnicalReceipts
      ? '匿名团队角色'
      : [live.role_label, live.runtime === ANTIGRAVITY_RUNTIME ? agentLabel(live.runtime) : '', live.model]
          .filter(Boolean).join(' · ');
    const headline = live.active
      ? (roleText ? `${roleText} 正在${phaseText}` : `团队正在${phaseText}`)
      : '最近一次进度回执';
    const titleEl = el('strong', headline, 'goal-live-headline');
    const meta = el('span', null, 'goal-live-meta');
    const streamBadge = el('span', getStreamConnected() ? '实时流已连' : '自动同步', 'goal-live-pill');
    meta.append(streamBadge);
    if (live.active) {
      const baseSeconds = Number(live.role_elapsed_seconds) || 0;
      const mountedAt = Date.now();
      const timerEl = el('span', '已运行 ' + formatElapsedSeconds(baseSeconds), 'goal-live-timer');
      meta.append(timerEl);
      if (typeof setInterval === 'function') {
        const tick = setInterval(() => {
          if (!timerEl.isConnected) { clearInterval(tick); return; }
          const delta = Math.floor((Date.now() - mountedAt) / 1000);
          timerEl.textContent = '已运行 ' + formatElapsedSeconds(baseSeconds + delta);
        }, 1000);
        tick?.unref?.();
      }
    }
    if (Number.isInteger(live.completed_roles) && Number.isInteger(live.total_role_limit)) {
      meta.append(el('span', `角色轮次 ${live.completed_roles}/${live.total_role_limit}`, 'goal-muted'));
    }
    if (showTechnicalReceipts && live.local_fast_repairs > 0) {
      meta.append(el('span', `小错快修 ${live.local_fast_repairs} 次`, 'goal-chip'));
    }
    top.append(dot, titleEl, meta);
    banner.append(top);
    if (showTechnicalReceipts && live.latest_check?.label) {
      const checkRow = el('p', '最近完成检查：' + live.latest_check.label, 'goal-live-check');
      banner.append(checkRow);
    }
    parent.append(banner);
  }

  function displayProgress(row, parent) {
    if (preparingRound(row)) {
      parent.append(el('h3', '执行进度'), el('p', '团队正在整理第 ' + row.continuation.round + ' 轮的要求。', 'goal-muted'));
      if (!row.journey?.approve) parent.append(scope(row));
      return;
    }
    const execution = row.execution, flow = execution?.goal_execution || {};
    const showTechnicalReceipts = canReadTechnicalReceipts(row);
    const steps = execution?.plan?.steps || [];
    const activeAssignment = flow.assignments?.findLast(item => item.step === execution?.step && item.state === 'dispatched');
    parent.append(el('h3', '执行进度'));
    displayLiveActivityBanner(row, parent, showTechnicalReceipts);
    const routeLabels = { direct: '直接实施', compare: '比较双方案' };
    const route = routeLabels[execution?.plan?.execution_route];
    if (route && showTechnicalReceipts) copy(parent, '已定路线 · ' + route, execution.plan.route_reason);
    if (showTechnicalReceipts && row.ticket_team) {
      const names = { lead: '负责人', implementer: '执行者', advisor: '只读顾问', design_advisor: '只读顾问', reviewer: '独立验收者' };
      const used = [...new Set((execution?.team_activity || []).filter(entry => entry.status === 'completed' && names[entry.role] && entry.model)
        .map(entry => [names[entry.role], entry.runtime === ANTIGRAVITY_RUNTIME ? agentLabel(entry.runtime) : '',
          entry.model, effortLabels[entry.effort] || entry.effort].filter(Boolean).join(' ')))];
      if (used.length) parent.append(el('p', '已完成的角色调用 · ' + used.join(' · '), 'goal-muted'));
    }
    if (!steps.length) parent.append(el('p', '尚无已登记的执行步骤。', 'goal-muted'));
    else {
      const list = el('ol', null, 'goal-steps');
      for (const [index, step] of steps.entries()) {
        const item = el('li');
        let label = stepStates[step.state] || '待核对';
        if (index === execution?.step && step.state !== 'completed') {
          if (execution.status === 'awaiting_preference') {
            label = proposalQuestion(preferenceOf(row)) ? '待选方案' :
              directionQuestion(preferenceOf(row)) ? '待定方向' : '待选样例';
          } else if (execution.status === 'awaiting_artifact_review') label = '待签收';
          else if (execution.status === 'budget_exhausted') label = '待补预算';
          else if (execution.status === 'blocked') label = '执行受阻';
          else if (row.journey?.inner_repair_status || row.journey?.phase === 'coordinate') label = row.journey.label;
          else if (activeAssignment && ['executing', 'reviewing'].includes(execution.status)) label = '正在' + (phases[activeAssignment.phase] || '推进');
        }
        item.append(el('span', label, 'goal-chip'), el('strong', step.title || step.objective));
        const stepRoute = routeLabels[step.execution_route];
        if (stepRoute && showTechnicalReceipts) item.append(el('small', stepRoute, 'goal-muted'));
        list.append(item);
      }
      parent.append(list);
    }
    if (showTechnicalReceipts) {
      displayTeamHandoffs(row, parent);
      displayInnerRepairs(row, parent);
    }
    const assignments = flow.assignments || [];
    if (showTechnicalReceipts && (row.ticket_team || assignments.length)) {
      const techBox = details('技术回执与派工凭据', 'tech-receipts', false, 'goal-secondary-box');
      if (row.ticket_team) {
        techBox.append(el('h4', 'Router 接单回执'));
        techBox.append(el('p', 'Router 已接单，本单有独立团队。'));
        const receipts = (flow.decisions || []).filter(item => ['run_bound', 'delivered'].includes(item.kind));
        for (const receipt of [...receipts].reverse()) {
          const label = receipt.kind === 'delivered' ? '本单已验收并登记交付' : '中台已接单 · Run ' + receipt.run;
          techBox.append(el('p', [time(receipt.at), label].filter(Boolean).join(' · ')));
        }
      }
      if (assignments.length) {
        techBox.append(el('h4', '派工与执行凭据'));
        textList(techBox, null, assignments.map(a => [
          phases[a.phase] || a.phase, assignmentStates[a.state] || a.state,
          a.run == null ? '' : 'Run ' + a.run, a.receipt_source === 'recovery' ? '已核对封存回执并恢复' : '',
          '派工 ' + a.id,
        ].filter(Boolean).join(' · ')));
      }
      parent.append(techBox);
    }
    if (showTechnicalReceipts && execution?.error) copy(parent, '执行反馈', execution.error);
    if (!row.journey?.approve || !row.approval_terms) parent.append(scope(row));
  }

  function machineChecks(parent, checks, id) {
    const actual = (checks || []).filter(c => c.verifier_id !== 'human-review' &&
      c.verification_type !== 'HUMAN_REVIEW' && !['HUMAN_REQUIRED', 'HUMAN_PENDING'].includes(c.status));
    if (!actual.length) { parent.append(el('p', '尚无逐项机器验收结果。', 'goal-muted')); return; }
    const passed = actual.filter(c => c.status === 'PASS' || c.passed === true).length;
    const anyFailed = actual.some(c => c.status === 'FAIL' || c.passed === false);
    const box = details('机器验收 ' + passed + '/' + actual.length, id, false,
      'goal-checks-box ' + (passed === actual.length ? 'is-pass' : anyFailed ? 'is-fail' : 'is-pending'));
    if (id === 'machine') box.id = 'goal-section-checks';
    for (const check of actual) {
      const pass = check.status === 'PASS' || check.passed === true;
      const fail = check.status === 'FAIL' || check.passed === false;
      const state = pass ? '通过' : fail ? '未通过' : '待核对';
      const result = check.actual_result ?? check.actual ?? check.detail;
      const expected = check.expected_result ?? check.expected;
      const verifier = [check.verifier_id, check.verifier_version].filter(Boolean).join(' · ');
      const item = el('div', null, 'goal-check-row ' + (pass ? 'is-pass' : fail ? 'is-fail' : 'is-pending'));
      const heading = el('h4');
      heading.append(el('span', state, 'goal-check-badge ' + (pass ? 'is-pass' : fail ? 'is-fail' : 'is-pending')),
        el('span', ' ' + (check.description || check.id || check.criterion_id)));
      item.append(heading, el('p', [
        expected != null ? '预期 ' + renderValue(expected) : '', result != null ? '实际 ' + renderValue(result) : '',
        verifier, check.run == null ? '' : 'Run ' + check.run,
      ].filter(Boolean).join('\n') || '已登记' + state, 'goal-copy-block'));
      box.append(item);
    }
    parent.append(box);
  }

  function displayFiles(row, candidate, parent, label, downloadable = true, { onQuoteLine = null } = {}) {
    const files = Object.entries(candidate.files || {});
    const meta = (candidate.artifact_sha256 || (formalModelInputConsent && files.some(([, sha]) => typeof sha === 'string')))
      ? details('归档摘要 SHA-256', 'summary-' + candidate.assignment, false, 'goal-secondary-box')
      : null;
    if (candidate.artifact_sha256) meta.append(el('code', candidate.artifact_sha256));
    if (meta && !formalModelInputConsent) parent.append(meta);
    for (const [path, sha] of files) {
      const file = el('div', null, 'goal-file');
      if (downloadable && candidate.assignment) {
        if (/\.(html?|md|txt|csv|json|js|mjs|ts|py|css|sh|ya?ml|toml|sql)$/i.test(path)) {
          const versionLabel = (candidate.round ? `第 ${candidate.round} 轮 · ` : '') + label;
          previewTextFile(row.id, candidate.assignment, path, file, config, { onQuoteLine, versionLabel });
        }
        downloadFile(row.id, candidate.assignment, path, file, '下载 ' + label + ' · ' + path, config);
      } else file.append(el('strong', path));
      if (typeof sha === 'string') {
        if (formalModelInputConsent) meta.append(el('h4', path), el('code', sha, 'goal-muted'));
        else file.append(el('code', sha, 'goal-muted'));
      }
      parent.append(file);
    }
    if (meta && formalModelInputConsent) parent.append(meta);
  }

  function artifactDecision(row, candidate, parent) {
    const name = 'v' + candidate.sequence, reviewed = { candidate: candidate.assignment, artifact_sha256: candidate.artifact_sha256 };
    const draft = getDraft(row.id + '/artifact/' + candidate.assignment + '/' + candidate.artifact_sha256);
    const feedback = actionStatus(parent);
    const signoff = writeButton('签收 ' + name, 'goal-accept-artifact', () => {
      approveAction('签收交付 ' + name, '签收后归档当前候选。\n归档摘要 ' + candidate.artifact_sha256, '确认签收',
        () => perform(row, 'accept_artifact', reviewed, feedback, '已签收交付 ' + name + '。', draft, 'artifacts'));
    }, true);
    if (!blindRequired(row, candidate) || blindLocked(row, candidate)) parent.append(signoff);
    if (!canSendText(row)) return null;
    const rejection = details('退回 ' + name, 'return-' + candidate.assignment, Boolean(draft.data.reason));
    const { group, field } = input('这版需要改哪里？（可点击上方预览或 Diff 的「引用」自动插入原文位置）', draft, 'reason', 'goal-return-reason', { required: true, maxLength: 1000 });
    rejection.append(group, writeButton('退回 ' + name + ' 继续修改', 'goal-return-artifact', () => {
      if (!field.value.trim()) { feedback.textContent = '请输入退回理由。'; field.focus(); return; }
      const reason = field.value;
      const submit = (consent = {}) => perform(row, 'return_artifact', { ...reviewed, reason, ...consent },
        feedback, '已记录 ' + name + ' 的退回理由。', draft, 'artifacts');
      if (requiresModelConsent(row)) {
        askModelInputConsent(row, '退回 ' + name + ' 后，理由会用于继续修改这版交付。', '同意并退回', submit);
      } else submit();
    }));
    parent.append(rejection);
    return {
      appendQuote(quote) {
        if (!quote?.formatted) return;
        rejection.open = true;
        const currentText = field.value;
        const addition = quote.formatted + '\n修改意见：';
        const nextValue = currentText ? `${currentText}\n\n${addition}` : addition;
        if (nextValue.length > field.maxLength) {
          feedback.textContent = '添加这条引用会超过退回理由的字数上限，请先缩短填写内容。';
          field.focus();
          return;
        }
        field.value = nextValue;
        draft.save({ reason: field.value });
        rejection.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
        field.focus();
      },
    };
  }

  function displayDevelopmentDelivery(parent, delivery, row = null) {
    if (!delivery) return;
    const labels = {
      unauthorized: '等待发布授权', awaiting_report: '已授权，等待交付回执',
      accepted: '发布流程已接单', reviewing: '正在独立审查', checking: '正在运行自动检查',
      reviewed: '审查已通过', merging: '正在合并', shipping: '正在发布',
      returned: '发布流程已退回', retrying: '正在重试发布流程',
      merged: 'PR 已合并，项目无线上服务', docs_only: '文档已合并，无需发布', live: '已上线，线上验证通过',
      scope_mismatch: '发布记录超出本次授权范围',
    };
    const ciLabels = {
      pending: ['CI 待回执', 'is-pending'],
      running: ['CI 检查中', 'is-pending'],
      passed: ['CI 已通过', 'is-pass'],
      failed: ['CI 未通过', 'is-fail'],
    };
    const { status, authorization, receipt, history } = delivery;
    const box = details('开发发布回执', 'development-delivery');
    box.id = 'goal-section-development-delivery';
    const summary = box.querySelector('summary');
    const match = authorization?.artifact_match;
    const checked = match?.files_checked;
    const matched = match?.mapping === 'same_path' && Number.isInteger(checked) && checked > 0;
    let label = labels[status];
    if (status === 'live') {
      if (!(receipt?.merge && receipt?.ship)) label = '线上验证待核对';
      else if (!matched) label = '该 PR 已上线，线上验证通过';
    }
    if (receipt?.detail === 'missing_independent_review') label = '缺少独立审查回执，合并已暂停';
    if (label) summary.append(el('small', label, 'goal-chip'));
    const ci = ciLabels[delivery.ci_status];
    if (ci) summary.append(el('small', ci[0], 'goal-check-badge ' + ci[1]));
    const safePrUrl = authorizedPrUrl(authorization);
    const auditPrompt = buildCodexAuditPrompt(delivery, row);
    if (authorization) {
      copy(box, '合并请求', authorization.repo + ' #' + authorization.number);
      if (delivery.branch) copy(box, '开发分支', delivery.branch);
      if (safePrUrl) {
        const prRow = el('div', null, 'goal-dev-pr-row');
        const link = el('a', '在 GitHub 打开 PR #' + authorization.number + ' ↗', 'goal-button quiet');
        link.href = safePrUrl;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        prRow.append(link);
        box.append(prRow);
      }
      copy(box, '授权范围', authorization.mode === 'release' ? '合并与发布' : '仅独立审查');
      copy(box, '审查提交', authorization.head);
      copy(box, '与本单交付的关系', matched ? '已核对 ' + checked + ' 个已验文件。' :
        '人工绑定，尚无 PR 文件与本单验收版本一致的核对记录。');
      if (matched && match.additional_pr_files?.length) {
        const extras = details('PR 中未纳入本单验收的文件', 'release-additional-files');
        const approved = new Set(match.approved_additional_files || []);
        textList(extras, null, match.additional_pr_files.map(path => path + (approved.has(path) ? ' · 已另行授权' : ' · 未纳入本单验收')));
        box.append(extras);
      }
    }
    if (receipt?.merge) copy(box, '合并提交', receipt.merge);
    if (receipt?.ship) copy(box, 'Ship 运行', String(receipt.ship));
    if (receipt?.at) copy(box, '最近回执', time(receipt.at));
    if (history?.length > 1) {
      textList(box, '同版发布记录', history.slice(1).flatMap(item =>
        labels[item.status] ? [[time(item.at), labels[item.status]].filter(Boolean).join(' · ')] : []));
    }
    parent.append(box);

    // 独立于只读发布回执的「推送后 Codex 集中审计」交接卡
    if (auditPrompt) {
      const auditBox = details('推送后 Codex 集中审计交接', 'codex-audit-' + authorization.number,
        !['merged', 'docs_only', 'live'].includes(status));
      auditBox.id = 'goal-section-codex-audit';
      const copyStatus = el('small', '', 'goal-muted');
      copyStatus.setAttribute('role', 'status');
      const metaRow = el('div', null, 'goal-dev-sha-row');
      if (delivery.branch) metaRow.append(el('code', delivery.branch, 'goal-dev-branch'));
      metaRow.append(
        el('span', '已推送 SHA：', 'goal-muted'),
        el('code', authorization.head),
        button('复制 SHA', async () => {
          try {
            await navigator.clipboard.writeText(authorization.head);
            copyStatus.textContent = '已复制完整 SHA。';
          } catch {
            copyStatus.textContent = authorization.head;
          }
        }, 'quiet'),
      );
      const auditBar = el('div', null, 'goal-dev-audit-bar');
      const auditBtn = button('一键复制「请 Codex 审计本 PR」指令', async () => {
        try {
          await navigator.clipboard.writeText(auditPrompt);
          copyStatus.textContent = '已复制 Codex 集中审计指令，可直接粘贴到 Codex 执行审计。';
        } catch {
          copyStatus.textContent = '请展开下方指令手动复制。';
        }
      }, 'primary');
      auditBtn.id = 'goal-copy-codex-audit';
      auditBar.append(auditBtn);
      if (safePrUrl) {
        const link = el('a', '打开 GitHub PR ↗', 'goal-button quiet');
        link.href = safePrUrl;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        auditBar.append(link);
      }
      auditBar.append(copyStatus);
      const promptPreview = details('查看生成的 Codex 审计指令', 'codex-audit-prompt');
      promptPreview.append(el('pre', auditPrompt, 'goal-draft-source'));
      auditBox.append(metaRow, auditBar, promptPreview);
      parent.append(auditBox);
    }
  }

  function continuationForm(row, parent) {
    const { round, base } = row.continuation;
    const draft = getDraft(row.id + '/continue/' + base.assignment + '/' + base.artifact_sha256);
    const form = details('继续修改或追问', 'continue-' + base.assignment, getSection() === 'continue' || Boolean(draft.data.text));
    form.id = 'goal-section-continue';
    form.className = 'goal-continue-form';
    form.append(el('p', '团队会从第 ' + round + ' 轮的文件接着做，已交付的版本可以随时下载。', 'goal-muted'));
    const { group, field } = input('接下来想改什么，或想再研究什么？', draft, 'text', 'goal-continue-text', { required: true });
    form.append(group);
    const feedback = actionStatus(form);
    form.append(writeButton('开始第 ' + (round + 1) + ' 轮', 'goal-start-round', () => {
      const text = field.value.trim();
      if (!text) { feedback.textContent = '先写下这次想改的地方或想追问的问题。'; field.focus(); return; }
      const submit = consent => perform(row, 'submit', {
        intent: 'continue', text, candidate: base.assignment,
        artifact_sha256: base.artifact_sha256, ...consent,
      }, feedback, '本轮要求已提交到原单。', draft, 'progress');
      askModelInputConsent(row, '小队会用这次要求和选定的已交付版本，在原单继续修改。', '同意并开始', submit);
    }, true));
    parent.append(form);
  }

  function displayArtifacts(row, parent) {
    const execution = row.execution, flow = execution?.goal_execution || {};
    const reviews = deliveriesOf(row);
    const preparing = preparingRound(row);
    const current = preparing ? null : reviews.at(-1);
    const delivery = preparing ? null : execution?.goal_delivery;
    const blindMode = blindRequired(row, current);
    const canDownloadHistory = !blindMode || execution?.status === 'completed';
    const canDownloadCurrent = current?.state === 'pending' && blindLocked(row, current);
    const protectedBallot = ['pending', 'cancelled'].includes(current?.state) && blindMode && !canDownloadCurrent;
    const existing = ['pending', 'accepted', 'cancelled'].includes(current?.state) ? current : delivery ||
      (current?.state === 'returned' ? current : null);
    parent.append(el('h3', '成果与验收'));
    let returnQuoteApi = null;
    const canQuoteReturn = Boolean(existing && row.journey?.artifact_review && current === existing && current.state === 'pending' && canSendText(row) && !protectedBallot);
    const onQuoteLine = canQuoteReturn ? quote => returnQuoteApi?.appendQuote(quote) : null;
    const diffSlot = el('div');
    if (existing) {
      const name = 'v' + (existing.sequence || Math.max(1, reviews.length));
      const cancelled = existing.state === 'cancelled' || (existing.state === 'pending' && row.status === 'STOPPED');
      const state = cancelled ? '取消时未签收' : protectedBallot
        ? (currentBlindStatus(row, existing) === 'awaiting_ballot' ? '待盲评' : '匿名材料待核对')
        : ({ pending: '待签收', returned: '已退回', accepted: '已签收' }[existing.state] || '已归档');
      const round = row.continuation?.round;
      parent.append(el('h4', (round > 1 ? '第 ' + round + ' 轮 · ' : '') + '交付 ' + name + ' · ' + state));
      if (!protectedBallot) displayFiles(row, existing, parent, name, canDownloadHistory || (existing === current && canDownloadCurrent), { onQuoteLine });
      parent.append(diffSlot);
      if (canContinue(row) && canSendText(row)) continuationForm(row, parent);
      machineChecks(parent, existing.checks || flow.validation?.checks, 'machine');
      if (!cancelled && ((existing === current && blindRequired(row, existing)) || sameBlindCandidate(row.blind_review, existing))) {
        displayBlindReview(row, existing, parent, {
          supportsExperiments,
          getDraft,
          actionStatus,
          writeButton,
          approveAction,
          perform,
        });
      }
      textList(parent, '本人验收', existing.human_criteria || row.acceptance_contract?.human_review_requirements);
      if (existing.reason) copy(parent, '退回理由', existing.reason);
      if (row.journey?.artifact_review && current === existing && current.state === 'pending') {
        returnQuoteApi = artifactDecision(row, current, parent);
      }
    } else {
      parent.append(el('p', row.continuation?.round > 1 ? '第 ' + row.continuation.round + ' 轮尚未交付。' : '尚无经过独立核验的交付文件。', 'goal-muted'));
      if (!preparing) machineChecks(parent, flow.validation?.checks, 'machine');
    }
    if (!preparing && canReadTechnicalReceipts(row)) {
      displayDevelopmentDelivery(parent, row.development_delivery, row);
      displayInnerRepairs(row, parent);
    }
    const archived = new Map((row.prior_deliveries || []).map(item => [item.assignment, item]));
    for (const item of reviews.filter(item => item !== existing)) {
      if (!archived.has(item.assignment)) archived.set(item.assignment, { ...item, round: row.continuation?.execution_round });
    }
    if (preparing && execution?.goal_delivery && !archived.has(execution.goal_delivery.assignment)) {
      archived.set(execution.goal_delivery.assignment, { ...execution.goal_delivery, round: row.continuation.execution_round });
    }
    const signedHistoryOnCancel = item => row.status === 'STOPPED' && item.state === 'accepted';
    const past = [...archived.values()].reverse().filter(item => !protectedBallot || signedHistoryOnCancel(item));
    if (existing && !protectedBallot && canDownloadHistory) {
      const chronological = [...past].reverse().concat([existing]);
      if (chronological.length >= 2) {
        mountArtifactDiffViewer({
          container: diffSlot,
          row,
          versions: chronological,
          config,
          onQuoteLine,
        });
      }
    }
    if (past.length) {
      const history = details('历史交付版本（' + past.length + '）', 'past-deliveries', getSection() === 'versions');
      history.id = 'goal-section-versions';
      for (const item of past) {
        const name = 'v' + (item.sequence || 1);
        const version = details((item.round ? '第 ' + item.round + ' 轮' : '授权 v' + item.mandate_revision) + ' · 交付 ' + name, 'archive-' + item.assignment);
        copy(version, '当轮修改要求', item.change_request);
        copy(version, '退回理由', item.reason);
        displayFiles(row, item, version, name, canDownloadHistory || signedHistoryOnCancel(item));
        machineChecks(version, item.checks, 'machine-' + item.assignment);
        history.append(version);
      }
      parent.append(history);
    }
  }

  function displayRouterFeedback(row, parent) {
    if (!row.ticket_team) return;
    const box = details('补充资料与反馈', 'router-feedback', getSection() === 'feedback');
    box.id = 'goal-section-feedback';
    const subscribed = row.status !== 'STOPPED';
    box.append(el('p', subscribed ? '已订阅本单。补充资料和测试、评审结果会登记到原单。' : '这张工单已取消。', 'goal-muted'));
    const channels = { web: '网页', dsh: 'DSH', feishu: '飞书' };
    const bindings = [...new Set((row.subscription?.bindings || []).map(item => channels[item.source]).filter(channel => channel && channel !== '网页'))];
    if (bindings.length) box.append(el('p', '已关联' + bindings.join('、') + '会话。', 'goal-muted'));
    const feedbackArticle = item => {
      const article = el('article', null, 'goal-router-feedback');
      const state = item.handed_to_team ? '已交给团队' : item.allow_model_input === false ? '仅本机登记' : '已登记';
      const stamp = [time(item.received_at), channels[item.source], state].filter(Boolean).join(' · ');
      if (stamp) article.append(el('small', stamp, 'goal-muted'));
      if (item.text) article.append(el('p', item.text, 'goal-copy-block'));
      if (item.draft_unaffected) article.append(el('p', '当前初稿保持原版，补充已登记供后续使用。', 'goal-muted'));
      if (item.candidate_unaffected) {
        article.append(el('p', row.execution?.status === 'awaiting_artifact_review'
          ? '当前候选已封存。这条补充未纳入本版验收。若作品需要修改，请在「成果与验收」中退回。'
          : '这条补充登记在交付之后。要修改作品，请在已交付版本选择「继续修改或追问」。', 'goal-muted'));
      }
      return article;
    };
    if (subscribed && canSendText(row)) {
      const draft = getDraft(row.id + '/router-feedback');
      const { group, field } = input('补充资料、测试结果或评审意见', draft, 'text', 'goal-supplement-text', { required: true });
      const refHost = el('div');
      if (!supplementSelections.has(row.id)) supplementSelections.set(row.id, []);
      const refPicker = mountLocalRefPicker({
        container: refHost,
        request,
        config,
        idPrefix: 'goal-supp-ref',
        initialItems: supplementSelections.get(row.id) || [],
        onChange: items => {
          if (!refHost.isConnected) return;
          supplementSelections.set(row.id, items.map(item => ({ ...item })));
        },
      });
      currentSupplementPicker = { id: row.id, host: refHost, picker: refPicker };
      box.append(group, refHost);
      const status = actionStatus(box);
      box.append(writeButton('补充到原单', 'goal-submit-supplement', () => {
        const note = field.value.trim();
        const refBlock = refPicker?.formatBlock?.() || '';
        const selectedRefs = refPicker?.getSelected?.() || [];
        if (!note && !refBlock) { status.textContent = '请填写要补充的内容，或选择本机参考文件。'; field.focus(); return; }
        const text = [note, refBlock].filter(Boolean).join('\n\n');
        if (Array.from(text).length > 6000) {
          status.textContent = '补充内容与摘录合计超过 6000 字，请缩短说明或减少参考文件。';
          return;
        }
        const refsSnapshot = supplementSelections.get(row.id);
        const submit = async (consent = {}) => {
          if (supplementSelections.get(row.id) !== refsSnapshot) {
            status.textContent = '参考文件已变化，请重新核对发送范围。';
            return;
          }
          const accepted = await perform(row, 'submit', { intent: 'supplement', text, ...consent },
            status, '补充已登记到原单。', draft);
          if (!accepted || supplementSelections.get(row.id) !== refsSnapshot) return;
          supplementSelections.delete(row.id);
          if (currentSupplementPicker?.id === row.id && currentSupplementPicker.host.isConnected) {
            currentSupplementPicker.picker?.clear();
          }
        };
        const refNotice = selectedRefs.length
          ? `本次包含以下 ${selectedRefs.length} 份本机只读摘录（原件留在本机）：${selectedRefs.map(f => f.name).join('、')}`
          : '';
        if (requiresModelConsent(row)) askModelInputConsent(row, '这次补充会作为本单小队处理时的参考。', '同意并补充', submit, refNotice);
        else submit();
      }));
    }
    const [latest, ...older] = row.subscription?.entries || [];
    if (latest) box.append(feedbackArticle(latest));
    if (older.length) {
      const history = details('更早的补充', 'router-feedback-history');
      history.append(...older.map(feedbackArticle));
      box.append(history);
    }
    parent.append(box);
  }

  function displayTechnicalDecisions(row, parent) {
    const execution = row.execution, decisions = execution?.goal_execution?.decisions || [];
    if (supportsExperiments) displayBlindHistory(row, parent, { call, getFocused });
    const diagnostics = details('角色、工具与派工记录', 'outer-history', getSection() === 'outer-history', 'goal-secondary-box');
    diagnostics.id = 'goal-section-outer-history';
    for (const item of execution?.team_activity || []) {
      const roleLabel = { lead: '负责人', advisor: '只读顾问', design_advisor: '设计顾问', implementer: '执行者', reviewer: '独立复核者' }[item.role] || item.role;
      const google = item.runtime === ANTIGRAVITY_RUNTIME;
      const activity = details([roleLabel, google ? agentLabel(item.runtime) : '', item.model, effortLabels[item.effort] || item.effort].filter(Boolean).join(' · '),
        'activity-' + (item.turn || item.assignment));
      copy(activity, '回执', item.summary);
      const tokenCount = item.usage?.total_tokens;
      activity.append(el('p', Number.isSafeInteger(tokenCount) && tokenCount >= 0 ? '已上报 ' + tokenCount.toLocaleString('zh-CN') + ' tokens' : '用量未报告', 'goal-muted'));
      copy(activity, '会话与轮次', [item.session, item.turn].filter(Boolean).join(' / '));
      copy(activity, '派工', item.assignment);
      if (google) {
        textList(activity, '已提交给本轮的候选文本', item.tools?.flatMap(tool => (tool.candidate_reads || []).map(file => file.path)));
        const verifications = (item.tools || []).filter(tool => tool.name === 'antigravity_sandbox_verify');
        if (verifications.length) {
          textList(activity, '沙箱受控自测回执', verifications.map(v =>
            `${v.kind} · ${v.target} · ${v.status === 'completed' ? '通过' : '未通过'}（exit ${v.exit_code}, ${v.duration_ms ?? 0}ms）`));
        }
      } else textList(activity, '工具记录', item.tools);
      diagnostics.append(activity);
    }
    parent.append(diagnostics);
    if (callHistory) {
      const placeholder = el('div');
      diagnostics.append(placeholder);
      let calls;
      const load = () => {
        if (!diagnostics.open || calls) return;
        calls = callHistory(placeholder, call);
        calls.refresh(row.id, () => placeholder.isConnected && getFocused() === row.id);
      };
      diagnostics.ontoggle = load;
      load();
    }
    if (decisions.length) {
      const ledger = details('程序已登记的决定', 'engine-decisions', false, 'goal-secondary-box');
      textList(ledger, null, decisions);
      diagnostics.append(ledger);
    }
  }

  function displayDecisions(row, parent) {
    const execution = row.execution, flow = execution?.goal_execution || {};
    const decisions = flow.decisions || [];
    const candidate = deliveriesOf(row).at(-1);
    const showTechnicalReceipts = canReadTechnicalReceipts(row);
    const changesBlockedByBlindReview = blindRequired(row, candidate) && !blindLocked(row, candidate) &&
      (execution?.status !== 'completed' || ['pending', 'cancelled'].includes(candidate?.state));
    parent.append(el('h3', '决定与记录'));
    displayRouterFeedback(row, parent);
    if (row.question?.answer && String(row.question.answer_status).toLowerCase() === 'answered') {
      copy(parent, '已记录的澄清', row.question.answer);
    }
    const answers = showTechnicalReceipts
      ? execution?.preference_answers || decisions.filter(entry => entry.kind === 'preference_answered')
      : [];
    const question = flow.pending_preference;
    const answered = showTechnicalReceipts && question?.answer && Array.isArray(question.options) && question.options.length;
    const isQuestion = record => answered && ((question.id && record.question === question.id) ||
      (question.answer.event && (record.answer || record).event === question.answer.event));
    if (answered) {
      const answer = question.answer;
      const chosen = answer.option_id || answer.option?.id;
      const selected = question.options.find(option => chosen && option.id === chosen);
      const direction = directionQuestion(question);
      parent.append(el('h4', [direction ? stepLabel(question.step) : '', selected ? '已选 · ' + selected.label :
        (direction ? '已提交修改方向' : '已提交样例意见')].filter(Boolean).join(' · ')));
      if (answer.text) parent.append(el('p', answer.text, 'goal-copy-block'));
      const record = answers.find(isQuestion);
      const channel = { web: '网页', dsh: 'DSH', feishu: '飞书' }[record?.source || answer.source] || record?.source || answer.source;
      if (record?.at || channel) parent.append(el('small', [time(record?.at), channel].filter(Boolean).join(' · '), 'goal-muted'));
      const previous = details(proposalQuestion(question) ? '回看当时的方案' : direction ? '回看当时的方向' : (question.options.length === 3 ? '回看三组样例' : '回看当时的样例'),
        'answered-preference-' + question.id);
      const digest = question.draft_sha256 || question.candidate_digest;
      if (direction && digest) draftVersion(previous, '当时所见的初稿版本', digest);
      if (question.prompt) previous.append(el('p', question.prompt, 'goal-copy-block'));
      for (const option of question.options) {
        previous.append(el('h4', option.label + (selected === option ? ' · 已选' : '')));
        if (option.text) previous.append(el('p', option.text, 'goal-copy-block'));
      }
      parent.append(previous);
    }
    for (const record of [...answers].reverse()) {
      if (isQuestion(record)) continue;
      const answer = record.answer || record;
      const label = answer.option?.label || answer.option_label || answer.option_id;
      copy(parent, '已记录的选择', [label, answer.text].filter(Boolean).join('\n'));
      const channel = { web: '网页', dsh: 'DSH', feishu: '飞书' }[record.source] || record.source;
      if (record.at || channel) parent.append(el('small', [time(record.at), channel].filter(Boolean).join(' · '), 'goal-muted'));
      if (answer.option?.text) {
        const sample = details('查看当时选择的样例', 'chosen-' + record.question);
        sample.append(el('p', answer.option.text, 'goal-copy-block'));
        parent.append(sample);
      }
    }
    const history = details('工单记录', 'timeline', getSection() === 'timeline');
    history.id = 'goal-section-timeline';
    for (const item of [...(execution?.events || [])].reverse()) {
      history.append(el('p', [time(item.at), item.title].filter(Boolean).join(' · ')));
    }
    if (!history.querySelector('p')) history.append(el('p', '尚无执行记录。', 'goal-muted'));
    parent.append(history);
    if (showTechnicalReceipts) displayTechnicalDecisions(row, parent);
    if (changesBlockedByBlindReview) return;
    if (!canSendText(row) || canContinue(row) || row.journey?.modify === false || ['PAUSED', 'STOPPED'].includes(row.status) || row.journey?.artifact_review || preferenceOf(row) || currentClarification(row)) return;
    const update = details(row.ticket_team ? '变更目标或验收要求' : '补充或修改要求', 'revisions', getSection() === 'revisions');
    update.id = 'goal-section-revisions';
    const draft = getDraft(row.id + '/changes/' + row.revision);
    const contract = row.goal_contract || {};
    const requirements = ['deliverables', 'required_capabilities', 'nonfunctional_requirements', 'design_conditions', 'constraints', 'assumptions', 'out_of_scope', 'preferences']
      .flatMap(key => contract[key] || []);
    const suggested = item => ['MODEL_PROPOSED', 'CONTEXT_DERIVED'].includes(item.source);
    const replaceable = requirements.filter(item => ['USER_EXPLICIT', 'USER_CONFIRMED'].includes(item.source) || (row.ticket_team && suggested(item)));
    function requirementChoices(box, items, selection, key) {
      const choices = [];
      for (const item of items) {
        const label = el('label', null, 'goal-optional-signoff');
        const selected = el('input');
        selected.type = 'checkbox';
        selected.value = item.requirement_id;
        selected.checked = (selection.data[key] || []).includes(selected.value);
        selected.onchange = () => selection.save({ [key]: choices.filter(option => option.checked).map(option => option.value) });
        const text = suggested(item) ? '建议 · ' + item.description : item.description;
        choices.push(selected);
        label.append(selected, el('span', text));
        box.append(label);
      }
      return () => choices.filter(option => option.checked).map(option => option.value);
    }
    const replace = details('选择要替换的原要求', 'replace');
    const selectedReplacements = requirementChoices(replace, replaceable, draft, 'replacing');
    if (replaceable.length) update.append(replace);
    const { group, field } = input(row.ticket_team ? '目标或验收要求要怎么改？' : '希望补充或修改什么？', draft, 'text', 'goal-revision-text', { required: true });
    update.append(group);
    const feedback = actionStatus(update);
    update.append(writeButton(row.ticket_team ? '提交变更' : '提交本单要求', 'goal-submit-revision', () => {
      if (!field.value.trim()) { feedback.textContent = '请填写要求。'; field.focus(); return; }
      const replace_requirement_ids = selectedReplacements();
      const text = field.value;
      const submit = (consent = {}) => perform(row, 'submit', {
        text, ...consent, ...(row.ticket_team ? { intent: 'change' } : {}),
        replace_requirement_ids: replace_requirement_ids.length ? replace_requirement_ids : undefined,
      }, feedback, row.ticket_team ? '变更请求已登记。' : '补充或修改已登记。', draft);
      const replacement = replace_requirement_ids.length ? '替换选中的 ' + replace_requirement_ids.length + ' 项要求，并重新核对契约。' : '';
      if (requiresModelConsent(row)) {
        askModelInputConsent(row, '你填写的要求会用于重新整理本单的目标和验收条件。', '同意并提交', submit, replacement);
      } else if (replacement) approveAction('确认替换原要求', replacement, '确认替换', submit);
      else submit();
    }));
    const suggestions = row.ticket_team ? requirements.filter(suggested) : [];
    if (suggestions.length) {
      const withdrawal = details('撤回模型建议', 'withdraw-requirements');
      const withdrawn = getDraft(row.id + '/withdraw/' + row.revision);
      withdrawal.id = 'goal-withdraw-requirements';
      const selectedWithdrawals = requirementChoices(withdrawal, suggestions, withdrawn, 'withdrawing');
      const status = actionStatus(withdrawal);
      withdrawal.append(writeButton('撤回所选建议', 'goal-submit-withdrawal', () => {
        const withdraw_requirement_ids = selectedWithdrawals();
        if (!withdraw_requirement_ids.length) { status.textContent = '请先勾选要撤回的建议。'; return; }
        const text = '撤回所选模型建议';
        const submit = consent => perform(row, 'submit', { text, intent: 'change', withdraw_requirement_ids, ...consent },
          status, '撤回请求已登记。', withdrawn);
        askModelInputConsent(row, '团队会收到撤回 ' + withdraw_requirement_ids.length + ' 项建议的请求，并重新整理本单的目标和验收条件。',
          '同意并撤回', submit);
      }));
      update.append(withdrawal);
    }
    parent.append(update);
  }

  return {
    scope,
    budgetDecision,
    preferenceForm,
    authorizeIntake,
    clarificationForm,
    requestTeamPlan,
    approval,
    displayProgress,
    displayArtifacts,
    displayDecisions,
  };
}
