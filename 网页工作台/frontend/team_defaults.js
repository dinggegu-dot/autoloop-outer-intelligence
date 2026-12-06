// Agent 小队配置控件、服务端默认小队版本同步（乐观锁 CAS / 409 冲突保护）与资料接收方判定。

import { outerCommandUrl } from './config.js';
import { el } from './dom_helpers.js';
import { effortLabels, roleLabels, teamReviewModes } from './ticket_projection.js';

export const CODEX_RUNTIME = 'codex-app-server';
export const ANTIGRAVITY_RUNTIME = 'antigravity-cli';
export const DETERMINISTIC_RUNTIME = 'deterministic';
export const DEFAULT_TEAM_STORAGE_KEY = 'odyssey.team-profile.v1';

const ACTIVE_CLI_ROLES = ['intake', 'acceptance', 'coordinator', 'lead', 'advisor', 'design_advisor', 'implementer', 'reviewer'];

export const teamUsesAntigravity = choices => Object.values(choices || {}).some(
  choice => choice?.runtime === ANTIGRAVITY_RUNTIME,
);

export function teamUsesCodex(choices) {
  if (!choices || typeof choices !== 'object') return true;
  const entries = Object.entries(choices);
  if (!entries.length) return true;
  if (choices.steward?.runtime === CODEX_RUNTIME) return true;
  // 只有当所有 8 个外层+内层活跃角色都显式绑定到非 Codex（且管家未绑定 Codex）时，才完全不调用 Codex。
  const allActiveBound = ACTIVE_CLI_ROLES.every(role => Boolean(choices[role]?.runtime));
  if (!allActiveBound) return true;
  return ACTIVE_CLI_ROLES.some(role => choices[role]?.runtime === CODEX_RUNTIME);
}

export function teamRecipient(googleOrChoices) {
  if (typeof googleOrChoices === 'boolean') {
    return googleOrChoices ? 'Codex 和 Google Antigravity' : 'Codex';
  }
  const google = teamUsesAntigravity(googleOrChoices);
  const codex = teamUsesCodex(googleOrChoices);
  if (google && !codex) return 'Google Antigravity';
  if (google && codex) return 'Codex 和 Google Antigravity';
  return 'Codex';
}

export const agentLabel = runtime => ({
  'codex-app-server': 'Codex',
  'antigravity-cli': 'Google Antigravity',
  'deterministic': '本机确定性规则',
})[runtime] || runtime;

export function mountTeamReviewControl(anchor, initial = '') {
  const field = el('label', '团队审稿');
  field.id = 'team-review-field';
  const select = el('select');
  select.id = 'team-review-mode';
  select.name = 'team_review_mode';
  const automatic = el('option', '简单直接做，复杂再比较');
  automatic.value = '';
  select.append(automatic);
  for (const value of ['review', 'review_and_decide']) {
    const { label } = teamReviewModes[value];
    const option = el('option', label);
    option.value = value;
    select.append(option);
  }
  if (['review', 'review_and_decide'].includes(initial)) select.value = initial;
  const hint = el('small', '团队分步交付，到第 2 步请你选方向。', 'goal-muted');
  hint.id = 'team-review-hint';
  const showHint = () => { hint.hidden = select.value !== 'review_and_decide'; };
  select.onchange = showHint;
  select.setAttribute('aria-describedby', hint.id);
  field.append(select, hint);
  anchor.after(field);
  const sync = enabled => { field.hidden = !enabled; select.disabled = !enabled; showHint(); };
  sync(false);
  return sync;
}

export function summarizeTeamChoices(choices, catalogue = null) {
  const entries = choices && typeof choices === 'object' ? Object.entries(choices) : [];
  if (!entries.length) {
    return {
      customized: false,
      usesGoogle: false,
      label: '默认小队（Sol / Astra）',
      detail: '负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra',
    };
  }
  const agents = catalogue?.all_agents || catalogue?.agents || {};
  const names = catalogue?.all_roles || catalogue?.roles || roleLabels;
  const efforts = catalogue?.efforts || effortLabels;
  const usesGoogle = teamUsesAntigravity(choices);
  const usesCodex = teamUsesCodex(choices);
  const describe = ([role, choice]) => {
    const roleName = names[role] || role;
    const agent = agents[choice.runtime];
    const modelName = agent?.models?.[choice.model] || choice.model;
    const runtimePrefix = choice.runtime === ANTIGRAVITY_RUNTIME ? 'Antigravity · '
      : (choice.runtime === DETERMINISTIC_RUNTIME ? '' : '');
    const effortText = choice.effort && efforts[choice.effort] ? '（' + efforts[choice.effort] + '）' : '';
    return roleName + '：' + runtimePrefix + modelName + effortText;
  };
  const items = entries.map(describe);
  const head = items.slice(0, 2).join('；');
  const suffix = items.length > 2 ? ' 等 ' + items.length + ' 项' : '';
  const summaryLabel = (usesGoogle && !usesCodex)
    ? '全 Antigravity（Ultra 5x · 免 Codex）'
    : `已自定义小队（${entries.length} 项）`;
  return {
    customized: true,
    usesGoogle,
    usesCodex,
    label: summaryLabel,
    detail: head + suffix,
  };
}

export function mountTeamProfileControl(anchor, loadOptions, {
  initial = null,
  onSave = null,
  onLoaded = null,
  onEditStateChange = null,
  embedded = false,
} = {}) {
  const panel = el(embedded ? 'section' : 'details', null, 'team-profile-options');
  const summary = embedded ? el('div', null, 'team-profile-heading') : el('summary');
  const summaryTitle = el('span', null, 'team-profile-title');
  const summaryBadge = el('span', null, 'team-profile-badge');
  summary.append(summaryTitle, summaryBadge);
  const status = el('p', null, 'goal-muted');
  status.setAttribute('role', 'status');
  const reset = el('button', onSave ? '恢复默认' : '使用系统默认', 'team-profile-reset');
  reset.type = 'button';
  reset.hidden = true;
  const save = el('button', '保存默认小队', 'team-profile-save');
  save.type = 'button';
  save.hidden = true;
  const feedback = el('p', null, 'goal-muted team-profile-feedback');
  feedback.setAttribute('role', 'status');
  const presetBar = el('div', null, 'team-preset-bar');
  presetBar.hidden = true;
  const groupGrid = el('div', null, 'team-group-grid');
  groupGrid.hidden = true;
  const rows = el('div', null, 'team-profile-rows');
  const actions = el('div', null, 'team-profile-actions');
  actions.append(reset, save);
  panel.hidden = true;
  panel.append(summary, status, presetBar, groupGrid, rows, actions, feedback);
  anchor.after(panel);
  const fields = new Map();
  const groupControls = new Map();
  const unavailableMessage = '部分选项当前不可用。请为相应角色重新选择。';
  let loadPromise = null, saving = false, pending = initial, loadedOptions = null, userEdited = false, localUnsynced = false, editVersion = 0, loadState = 'idle';
  const unresolved = new Set();

  const choices = () => {
    if (!fields.size) return pending;
    const result = {};
    for (const [role, { runtime, model, effort, defaults }] of fields) {
      const isInnerDefault = !defaults.alwaysEmitWhenMixed && role !== 'steward'
        && !['intake', 'acceptance', 'coordinator'].includes(role);
      const sameDefault = runtime.value === defaults.runtime && model.value === defaults.model
        && (isInnerDefault ? !effort.value : (!effort.value || effort.value === defaults.effort));
      if (sameDefault && !defaults.alwaysEmitWhenMixed) continue;
      result[role] = { runtime: runtime.value, model: model.value, effort: effort.value };
    }
    return Object.keys(result).length ? result : null;
  };
  const syncGroupControls = () => {
    for (const [, ctrl] of groupControls) {
      const first = fields.get(ctrl.roles[0]);
      if (!first) continue;
      ctrl.syncFromFields();
    }
  };
  const isDirty = () => Boolean(userEdited || saving || (onSave && localUnsynced));
  const invalid = () => unresolved.size || [...fields.values()].some(field => !field.model.value);
  const refresh = () => {
    const selection = choices();
    const label = onSave ? '默认小队' : '小队配置';
    summaryTitle.textContent = label + (!onSave && !selection ? '（选填）' : '');
    if (onSave) {
      if (saving) summaryBadge.textContent = '保存中…';
      else if (loadState === 'loading' || (loadState === 'idle' && !fields.size)) summaryBadge.textContent = '正在读取本机配置…';
      else if (loadState === 'error' && !fields.size) summaryBadge.textContent = '暂未同步 · 请重试';
      else if (userEdited) summaryBadge.textContent = '有未保存修改';
      else if (localUnsynced) summaryBadge.textContent = '仅本机旧配置 · 点保存同步到服务端';
      else summaryBadge.textContent = '本机已同步 · 跨浏览器通用';
      summaryBadge.hidden = false;
    } else if (selection) {
      summaryBadge.textContent = '已自定义 ' + Object.keys(selection).length + ' 项';
      summaryBadge.hidden = false;
    } else {
      summaryBadge.textContent = '默认 Sol / Astra';
      summaryBadge.hidden = false;
    }
    status.textContent = fields.size && invalid() ? unavailableMessage : '';
    for (const field of fields.values()) {
      field.runtime.disabled = Boolean(saving);
      field.model.disabled = Boolean(saving);
      field.effort.disabled = Boolean(saving || !field.model.value);
    }
    for (const ctrl of groupControls.values()) {
      ctrl.setDisabled(Boolean(saving));
    }
    for (const btn of presetBar.querySelectorAll('button[data-team-preset]')) {
      btn.disabled = Boolean(saving || btn.dataset.presetAvailable === 'false');
    }
    save.disabled = Boolean(invalid() || saving);
    reset.disabled = Boolean(saving);
    onEditStateChange?.(isDirty());
  };
  const labelSelect = (label, select) => {
    const control = el('label');
    select.setAttribute('aria-label', label);
    control.append(el('span', label), select);
    return control;
  };
  const fill = (select, options) => select.replaceChildren(...options.map(([value, name]) => new Option(name, value)));
  const buildFields = options => {
    presetBar.replaceChildren();
    groupGrid.replaceChildren();
    rows.replaceChildren();
    fields.clear();
    groupControls.clear();

    const useUnified = Boolean(options.all_roles && options.all_agents);
    const roles = useUnified ? options.all_roles : options.roles;
    const descriptions = useUnified ? (options.all_role_descriptions || {}) : (options.role_descriptions || {});
    const agents = useUnified ? options.all_agents : options.agents;
    const { defaults, efforts, outer_defaults: outerDefaults = {}, steward_default: stewardDefault = null } = options;

    // 1. 一键引擎预设栏（全 Codex / 全 Antigravity / 跨软件混搭）
    if (Array.isArray(options.presets) && options.presets.length) {
      presetBar.append(el('span', '一键引擎预设：', 'team-preset-label'));
      for (const preset of options.presets) {
        const btn = el('button', preset.label, 'team-preset-btn');
        btn.type = 'button';
        btn.disabled = !preset.available;
        btn.dataset.presetAvailable = preset.available ? 'true' : 'false';
        btn.title = preset.description || '';
        btn.dataset.teamPreset = preset.id;
        btn.addEventListener('click', () => {
          if (saving || !preset.selections) return;
          userEdited = true;
          editVersion += 1;
          apply(preset.selections);
          panel.dispatchEvent(new Event('input', { bubbles: true }));
          feedback.textContent = onSave
            ? `已套用预设「${preset.label}」，请点击「保存默认小队」生效。`
            : `已为本单套用预设「${preset.label}」。`;
        });
        presetBar.append(btn);
      }
      presetBar.hidden = false;
    } else {
      presetBar.hidden = true;
    }

    const roleContainer = Array.isArray(options.role_groups) && options.role_groups.length
      ? (() => {
          const adv = el('details', null, 'team-profile-advanced');
          adv.append(el('summary', `高级微调：展开全部 ${Object.keys(roles).length} 个独立角色`));
          const inner = el('div', null, 'team-profile-advanced-rows');
          adv.append(inner);
          rows.append(adv);
          return inner;
        })()
      : rows;

    for (const [role, name] of Object.entries(roles)) {
      const runtime = el('select'), model = el('select'), effort = el('select');
      const outerBase = outerDefaults[role];
      const defaultModel = outerBase ? outerBase.model : (role === 'steward' && stewardDefault ? stewardDefault.model : defaults.roles[role]);
      const defaultRuntime = outerBase ? outerBase.runtime : (role === 'steward' && stewardDefault ? stewardDefault.runtime : (defaults.role_runtimes?.[role] || defaults.runtime));
      const defaultEffortVal = outerBase ? outerBase.effort : (role === 'steward' && stewardDefault ? stewardDefault.effort : (defaults.efforts?.[role] || ''));
      const row = el('section', null, 'team-profile-role');
      row.dataset.teamRole = role;
      row.setAttribute('role', 'group');
      row.setAttribute('aria-label', name);
      const roleHead = el('div', null, 'team-profile-role-head');
      roleHead.append(el('h3', name));
      if (descriptions[role]) roleHead.append(el('small', descriptions[role], 'goal-muted'));
      row.append(roleHead);
      const roleAgents = Object.entries(agents).filter(([, agent]) => agent.roles.includes(role));
      fill(runtime, roleAgents.map(([id, agent]) => [id, agent.label]));
      const updateEffort = selected => {
        const agent = agents[runtime.value];
        const available = agent?.model_efforts?.[model.value] || (model.value ? (agent?.efforts || []) : []);
        const inherit = runtime.value === defaultRuntime;
        const defaultEffortText = role === 'lead' ? '按任务选择' : (efforts[defaultEffortVal] || '默认');
        fill(effort, [
          ...(inherit && role in (options.roles || {}) ? [['', defaultEffortText + '（默认）']] : []),
          ...available.map(value => [value, efforts[value] || value]),
        ]);
        effort.disabled = Boolean(saving || !model.value);
        if (selected !== undefined && [...effort.options].some(option => option.value === selected)) effort.value = selected;
        else if (inherit && defaultEffortVal && [...effort.options].some(option => option.value === defaultEffortVal) && !(role in (options.roles || {}))) {
          effort.value = defaultEffortVal;
        }
      };
      const updateAgent = (selected, selectedEffort) => {
        const agent = agents[runtime.value];
        if (!agent) return false;
        const models = Object.entries(agent.models || {});
        const available = selected === undefined || Object.hasOwn(agent.models || {}, selected);
        fill(model, [
          ...(!models.length || !available ? [['', models.length ? '请选择模型' : '当前无可用模型']] : []),
          ...models,
        ]);
        const locked = Object.entries(agent.unavailable_models || {});
        if (locked.length) {
          const group = el('optgroup');
          group.label = 'Ultra 目录 · 当前账号不可用';
          group.disabled = true;
          for (const [value, label] of locked) group.append(new Option(label, value));
          model.append(group);
        }
        if (selected !== undefined && available) model.value = selected;
        else if (runtime.value === defaultRuntime && available) model.value = defaultModel;
        updateEffort(selectedEffort);
        return available && (selectedEffort === undefined || effort.value === selectedEffort || (selectedEffort === '' && effort.value === defaultEffortVal));
      };
      const recordRoleDraft = () => {
        const next = { ...(pending || {}) };
        if (runtime.value === defaultRuntime && model.value === defaultModel && (!effort.value || effort.value === defaultEffortVal)) {
          delete next[role];
        } else {
          next[role] = { runtime: runtime.value, model: model.value, effort: effort.value };
        }
        pending = Object.keys(next).length ? next : null;
      };
      runtime.addEventListener('input', () => {
        userEdited = true;
        editVersion += 1;
        updateAgent();
        unresolved.delete(role);
        recordRoleDraft();
        syncGroupControls();
        refresh();
      });
      model.addEventListener('input', () => {
        userEdited = true;
        editVersion += 1;
        updateEffort();
        unresolved.delete(role);
        recordRoleDraft();
        syncGroupControls();
        refresh();
      });
      effort.addEventListener('input', () => {
        userEdited = true;
        editVersion += 1;
        unresolved.delete(role);
        recordRoleDraft();
        syncGroupControls();
        refresh();
      });
      row.append(labelSelect('Agent', runtime), labelSelect('模型', model), labelSelect('推理强度', effort));
      roleContainer.append(row);
      fields.set(role, {
        runtime, model, effort,
        defaults: { runtime: defaultRuntime, model: defaultModel, effort: defaultEffortVal },
        updateAgent,
      });
    }

    // 2. 4 大核心分组卡片 + 旁路管家（用户默认看到的主路由视图）
    if (Array.isArray(options.role_groups) && options.role_groups.length) {
      for (const grp of options.role_groups) {
        const memberRoles = (grp.roles || []).filter(r => fields.has(r));
        if (!memberRoles.length) continue;
        const card = el('article', null, 'team-group-card');
        card.dataset.roleGroup = grp.id;
        const head = el('div', null, 'team-group-head');
        head.append(el('strong', grp.label), el('small', grp.description || '', 'goal-muted'));
        const gRuntime = el('select'), gModel = el('select'), gEffort = el('select');
        const primaryRole = memberRoles[0];
        const roleAgents = Object.entries(agents).filter(([, agent]) => agent.roles.includes(primaryRole));
        fill(gRuntime, roleAgents.map(([id, agent]) => [id, agent.label]));
        const gMeta = el('small', '', 'goal-muted team-group-meta');

        const syncFromFields = () => {
          const runtimes = new Set(memberRoles.map(r => fields.get(r).runtime.value));
          const models = new Set(memberRoles.map(r => fields.get(r).model.value));
          const first = fields.get(primaryRole);
          gRuntime.value = first.runtime.value;
          const ag = agents[gRuntime.value];
          const availModels = Object.entries(ag?.models || {});
          fill(gModel, availModels.length ? availModels : [['', '当前无可用模型']]);
          if (Object.hasOwn(ag?.models || {}, first.model.value)) gModel.value = first.model.value;
          const availEffs = ag?.model_efforts?.[gModel.value] || (gModel.value ? (ag?.efforts || []) : []);
          fill(gEffort, availEffs.map(v => [v, efforts[v] || v]));
          const effectiveEff = first.effort.value || first.defaults.effort || '';
          if ([...gEffort.options].some(o => o.value === effectiveEff)) gEffort.value = effectiveEff;
          gMeta.textContent = (runtimes.size > 1 || models.size > 1)
            ? '组内子角色已分别微调（展开下方高级微调可逐项查看）'
            : `同步控制：${memberRoles.map(r => roles[r] || r).join('、')}`;
        };

        const applyGroupChange = (targetRuntime, targetModel, targetEffort) => {
          if (saving) return;
          userEdited = true;
          editVersion += 1;
          for (const r of memberRoles) {
            const f = fields.get(r);
            f.runtime.value = targetRuntime;
            f.updateAgent(targetModel, targetEffort);
            unresolved.delete(r);
          }
          pending = choices();
          syncFromFields();
          refresh();
          panel.dispatchEvent(new Event('input', { bubbles: true }));
        };

        gRuntime.addEventListener('input', () => {
          if (saving) return;
          const ag = agents[gRuntime.value];
          const firstModel = Object.keys(ag?.models || {})[0] || '';
          const availEffs = ag?.model_efforts?.[firstModel] || ag?.efforts || [''];
          const preferredEff = availEffs.includes('high') ? 'high' : (availEffs.includes('medium') ? 'medium' : availEffs[0]);
          applyGroupChange(gRuntime.value, firstModel, preferredEff || '');
        });
        gModel.addEventListener('input', () => {
          if (saving) return;
          const ag = agents[gRuntime.value];
          const availEffs = ag?.model_efforts?.[gModel.value] || ag?.efforts || [''];
          const nextEff = availEffs.includes(gEffort.value)
            ? gEffort.value
            : (availEffs.includes('high') ? 'high' : (availEffs.includes('medium') ? 'medium' : availEffs[0]));
          applyGroupChange(gRuntime.value, gModel.value, nextEff || '');
        });
        gEffort.addEventListener('input', () => {
          if (saving) return;
          applyGroupChange(gRuntime.value, gModel.value, gEffort.value);
        });

        const controlsRow = el('div', null, 'team-group-controls');
        controlsRow.append(labelSelect('引擎', gRuntime), labelSelect('模型', gModel), labelSelect('强度', gEffort));
        card.append(head, controlsRow, gMeta);
        groupGrid.append(card);
        groupControls.set(grp.id, {
          roles: memberRoles,
          syncFromFields,
          setDisabled(disabled) {
            gRuntime.disabled = disabled;
            gModel.disabled = disabled;
            gEffort.disabled = disabled || !gModel.value;
          },
        });
      }
      groupGrid.hidden = !groupGrid.children.length;
    } else {
      groupGrid.hidden = true;
    }
  };
  const load = async ({ force = false } = {}) => {
    if (fields.size) return loadedOptions;
    if (loadPromise) return loadPromise;
    if (!force && !embedded && !panel.open) return loadedOptions;
    loadState = 'loading';
    refresh();
    status.textContent = '正在读取小队选项…';
    loadPromise = (async () => {
      try {
        const options = await loadOptions();
        loadedOptions = options;
        loadState = 'loaded';
        const serverAuthoritative = options.saved_defaults_configured === true || options.saved_defaults != null;
        if (!userEdited && serverAuthoritative) {
          pending = options.saved_defaults ?? null;
          localUnsynced = false;
        } else if (!serverAuthoritative) {
          localUnsynced = Boolean(pending);
        }
        buildFields(options);
        apply(pending);
        reset.hidden = false;
        save.hidden = !onSave;
        onLoaded?.(options, choices());
        return options;
      } catch {
        loadState = 'error';
        rows.replaceChildren();
        fields.clear();
        refresh();
        status.textContent = embedded ? '暂时无法读取小队选项。' : '暂时无法读取小队选项。重新展开可重试。';
        return null;
      } finally {
        loadPromise = null;
      }
    })();
    return loadPromise;
  };
  const reload = async () => {
    if (!fields.size) return load({ force: true });
    if (loadPromise) return loadPromise;
    loadPromise = (async () => {
      try {
        const options = await loadOptions();
        loadedOptions = options;
        loadState = 'loaded';
        const keepLocal = Boolean(userEdited || saving || (onSave && localUnsynced));
        const preserved = pending;
        const serverAuthoritative = options.saved_defaults_configured === true || options.saved_defaults != null;
        const nextSelection = keepLocal ? preserved : (serverAuthoritative ? (options.saved_defaults ?? null) : preserved);
        if (serverAuthoritative && !keepLocal) localUnsynced = false;
        else if (!serverAuthoritative && !keepLocal) localUnsynced = Boolean(nextSelection);
        buildFields(options);
        apply(nextSelection);
        reset.hidden = false;
        save.hidden = !onSave;
        onLoaded?.(options, choices());
        return options;
      } catch {
        return null;
      } finally {
        loadPromise = null;
      }
    })();
    return loadPromise;
  };
  const apply = selection => {
    pending = selection;
    unresolved.clear();
    for (const [role, field] of fields) {
      const choice = selection?.[role];
      field.runtime.value = choice?.runtime || field.defaults.runtime;
      if (!field.runtime.value) {
        unresolved.add(role);
        field.runtime.value = field.defaults.runtime;
      }
      if (!field.updateAgent(choice?.model, choice?.effort)) unresolved.add(role);
    }
    syncGroupControls();
    refresh();
  };
  reset.addEventListener('click', () => {
    if (saving) return;
    userEdited = true;
    editVersion += 1;
    apply(null);
    feedback.textContent = '';
    panel.dispatchEvent(new Event('input', { bubbles: true }));
  });
  save.addEventListener('click', async () => {
    if (saving) return;
    if (invalid()) { feedback.textContent = unavailableMessage; return; }
    const saveVersion = editVersion;
    const snapshot = choices();
    saving = true;
    refresh();
    feedback.textContent = '正在保存到本机工作台…';
    try {
      const outcome = await onSave(snapshot);
      const synced = !(outcome && typeof outcome === 'object' && outcome.synced === false);
      const message = typeof outcome === 'string' ? outcome : outcome?.message;
      if (editVersion === saveVersion) {
        if (synced) {
          userEdited = false;
          localUnsynced = false;
          loadState = 'loaded';
        }
        feedback.textContent = message || '已保存。';
      } else {
        feedback.textContent = '已保存上一份配置，但当前仍有未保存的新修改，请再次点击保存。';
      }
    } catch (error) {
      feedback.textContent = error?.message || '保存失败，请稍后重试。';
    } finally {
      saving = false;
      refresh();
    }
  });
  panel.addEventListener('input', () => { feedback.textContent = ''; });
  panel.addEventListener('toggle', () => { if (panel.open) load(); });
  refresh();
  return {
    choices() {
      if (invalid()) throw Error(unavailableMessage);
      return choices();
    },
    apply(selection, { edited = false, synced = false } = {}) {
      userEdited = edited;
      if (synced) {
        localUnsynced = false;
        loadState = 'loaded';
      }
      apply(selection);
    },
    isDirty,
    load,
    reload,
    options: () => loadedOptions,
    show(enabled) {
      panel.hidden = !enabled;
      if (embedded) return;
      if (!enabled) panel.open = false;
      else if (onSave) { panel.open = true; load(); }
    },
  };
}

// 统一的服务端默认小队状态机：单调版本守卫、409 CAS 冲突确认、本机旧缓存保护与系统默认显式回退。
export function createTeamDefaultsSync({
  request,
  config,
  storageKey = DEFAULT_TEAM_STORAGE_KEY,
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
  confirmFn = typeof confirm === 'function' ? confirm : null,
  summarizeFn = summarizeTeamChoices,
  getTeamProfile = () => null,
  getDefaultTeamControl = () => null,
  hasPendingSubmit = () => false,
  onFallbackCleared = () => {},
  onStateChange = () => {},
  initialState = 'loading',
} = {}) {
  let savedTeamRoles = null;
  let savedTeamVersion = null;
  let editorTeamVersion = null;
  let pendingConflictVersion = null;
  let pendingConflictSummary = '';
  let teamCatalogue = null;
  let teamDefaultsState = initialState;
  let useSystemDefaultFallback = false;
  let optionsPromise = null;

  try {
    const saved = storage ? JSON.parse(storage.getItem(storageKey)) : null;
    if (saved && typeof saved === 'object' && !Array.isArray(saved)) savedTeamRoles = saved;
  } catch {}

  const describeRoles = roles => summarizeFn
    ? summarizeFn(roles, teamCatalogue).detail
    : (roles ? '已更新自定义分工' : '系统默认小队');

  const clearFallbackIfSafe = () => {
    const wasFallback = useSystemDefaultFallback;
    if (!hasPendingSubmit()) {
      useSystemDefaultFallback = false;
      onFallbackCleared(wasFallback);
    }
  };

  function applyAuthoritativeDefaults(serverDefaults, rawVer, {
    mode = 'get',
    authoritative = true,
    source = 'teamProfile',
  } = {}) {
    teamDefaultsState = 'ready';
    clearFallbackIfSafe();

    const incomingVer = Number.isInteger(rawVer) && rawVer >= 0 ? rawVer : null;
    const defaultTeamControl = getDefaultTeamControl();
    const teamProfile = getTeamProfile();

    if (incomingVer !== null && savedTeamVersion !== null && incomingVer < savedTeamVersion) {
      // 忽略落后于已确认版本的延迟 GET / 保存 / 冲突回执，保留最新分工预览、缓存与发送许可状态。
      if (mode === 'save' || (mode === 'get' && source === 'defaultTeam' && (editorTeamVersion === null || !defaultTeamControl || !defaultTeamControl.isDirty()))) {
        editorTeamVersion = incomingVer;
        pendingConflictVersion = savedTeamVersion;
        pendingConflictSummary = describeRoles(savedTeamRoles);
      } else if (mode === 'conflict') {
        pendingConflictVersion = savedTeamVersion;
        pendingConflictSummary = describeRoles(savedTeamRoles);
      }
      onStateChange();
      return { stale: true, effectiveDefaults: savedTeamRoles, effectiveVersion: savedTeamVersion };
    }

    if (incomingVer !== null) {
      savedTeamVersion = incomingVer;
      if (mode === 'save') {
        editorTeamVersion = incomingVer;
        pendingConflictVersion = null;
        pendingConflictSummary = '';
      } else if (mode === 'conflict') {
        pendingConflictVersion = incomingVer;
      } else if (source === 'defaultTeam' && (editorTeamVersion === null || !defaultTeamControl || !defaultTeamControl.isDirty())) {
        editorTeamVersion = incomingVer;
        pendingConflictVersion = null;
        pendingConflictSummary = '';
      }
    } else if (mode === 'save') {
      pendingConflictVersion = null;
      pendingConflictSummary = '';
    }

    if (authoritative) {
      const nextDefaults = serverDefaults ?? null;
      savedTeamRoles = nextDefaults;
      try {
        if (storage && (mode === 'save' || !defaultTeamControl?.isDirty())) {
          if (nextDefaults) storage.setItem(storageKey, JSON.stringify(nextDefaults));
          else storage.removeItem(storageKey);
        }
      } catch {}
      if ((mode === 'save' || mode === 'conflict') && !hasPendingSubmit() && teamProfile && !teamProfile.isDirty()) {
        teamProfile.apply(nextDefaults);
      }
    }

    if (mode === 'conflict') {
      pendingConflictSummary = describeRoles(savedTeamRoles);
    }

    onStateChange();
    return { stale: false, effectiveDefaults: savedTeamRoles, effectiveVersion: savedTeamVersion };
  }

  function adoptServerDefaults(options, source = 'teamProfile') {
    if (!options) return;
    const authoritative = options.saved_defaults_configured === true || options.saved_defaults != null;
    return applyAuthoritativeDefaults(options.saved_defaults ?? null, options.saved_defaults_version, {
      mode: 'get',
      authoritative,
      source,
    });
  }

  async function loadOptions() {
    if (!optionsPromise) {
      optionsPromise = request(outerCommandUrl(config, 'team-options')).then(result => {
        const incomingVer = Number.isInteger(result?.saved_defaults_version) && result.saved_defaults_version >= 0
          ? result.saved_defaults_version : null;
        // 若延迟返回的旧 GET 版本落后于本页已确认的新版本（刚保存或刚收到 409 最新配置），丢弃过期默认小队以免覆盖控件。
        const normalized = (incomingVer !== null && savedTeamVersion !== null && incomingVer < savedTeamVersion)
          ? {
              ...result,
              saved_defaults: savedTeamRoles,
              saved_defaults_configured: true,
              saved_defaults_version: savedTeamVersion,
            }
          : result;
        teamCatalogue = normalized;
        teamDefaultsState = 'ready';
        return normalized;
      }).catch(error => {
        optionsPromise = null;
        if (!teamCatalogue) teamDefaultsState = 'error';
        onStateChange();
        throw error;
      });
    }
    return optionsPromise;
  }

  function resetCache() {
    optionsPromise = null;
  }

  async function saveDefaults(choices) {
    let expectedVersion = editorTeamVersion;
    if (pendingConflictVersion !== null) {
      const promptText =
        '其他窗口已保存新版默认小队（最新已保存：' + (pendingConflictSummary || '已更新') +
        '）。确认以当前界面的未保存修改覆盖这份最新配置吗？' +
        '点「取消」会继续保留当前编辑，可刷新页面查看最新分工。';
      if (typeof confirmFn !== 'function' || !confirmFn(promptText)) {
        throw Error('已取消覆盖，您的未保存修改仍保留；可刷新页面同步最新分工。');
      }
      expectedVersion = pendingConflictVersion;
    }
    if (!Number.isInteger(expectedVersion) || expectedVersion < 0) {
      throw Error('尚未读取到本机默认小队版本，请刷新页面后再试。');
    }
    let response;
    try {
      response = await request(outerCommandUrl(config, 'save_team_defaults'), {
        team_roles: choices,
        expected_version: expectedVersion,
      });
    } catch (error) {
      if (error?.status === 409 && error?.payload?.conflict === true) {
        optionsPromise = null;
        applyAuthoritativeDefaults(
          error.payload.saved_defaults ?? null,
          error.payload.saved_defaults_version,
          { mode: 'conflict', authoritative: true },
        );
        const latestSummary = pendingConflictSummary || (savedTeamRoles ? '已更新自定义分工' : '系统默认小队');
        throw Error(
          '默认小队已在其他窗口更新（最新已保存：' + latestSummary +
          '）。您的未保存修改已保留且原版本已冻结；再次点击「保存默认小队」并在确认框同意后才会覆盖，或刷新页面同步最新分工。',
        );
      }
      throw error;
    }
    optionsPromise = null;
    const saved = response.saved_defaults ?? null;
    const applied = applyAuthoritativeDefaults(saved, response.saved_defaults_version, { mode: 'save', authoritative: true });
    if (applied.stale) {
      return {
        synced: false,
        applied,
        message: '本次保存已写入旧版本，但本页已读取到更新的默认小队配置（已保留最新分工预览与缓存）。如需覆盖最新分工，请刷新核对或再次保存确认。',
      };
    }
    return {
      synced: true,
      applied,
      message: saved
        ? '已保存到本机工作台，新建团队工单与跨浏览器访问都会默认使用这份分工。'
        : '已恢复系统默认小队，并同步到本机工作台。',
    };
  }

  return {
    get state() { return teamDefaultsState; },
    set state(v) { teamDefaultsState = v; },
    get savedRoles() { return savedTeamRoles; },
    set savedRoles(v) { savedTeamRoles = v; },
    get savedVersion() { return savedTeamVersion; },
    set savedVersion(v) { savedTeamVersion = v; },
    get editorVersion() { return editorTeamVersion; },
    set editorVersion(v) { editorTeamVersion = v; },
    get pendingConflictVersion() { return pendingConflictVersion; },
    set pendingConflictVersion(v) { pendingConflictVersion = v; },
    get pendingConflictSummary() { return pendingConflictSummary; },
    get catalogue() { return teamCatalogue; },
    get useSystemDefaultFallback() { return useSystemDefaultFallback; },
    set useSystemDefaultFallback(v) { useSystemDefaultFallback = Boolean(v); },
    loadOptions,
    resetCache,
    applyAuthoritativeDefaults,
    adoptServerDefaults,
    saveDefaults,
    clearFallbackIfSafe,
  };
}
