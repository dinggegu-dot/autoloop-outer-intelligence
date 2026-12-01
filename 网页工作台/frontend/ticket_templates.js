// 高频场景快捷工单模板管理与「按同配置再来一单」投影。

import { outerCommandUrl } from './config.js';
import { button, el } from './dom_helpers.js';
import { LOCAL_REF_BLOCK_HEADING } from './local_refs.js';

export const TEMPLATE_STORAGE_KEY = 'odyssey.ticket_templates.v1';

export const BUILTIN_TEMPLATES = Object.freeze([
  Object.freeze({
    id: 'builtin-weekly-review',
    builtin: true,
    category: '复盘',
    name: '周报 / 项目复盘汇总',
    goal: '请基于我提供的本周进展、阻塞与指标，整理一份结构清晰的项目周报（含核心成果、待决策风险、下周优先事项），输出 Markdown 文件 weekly-review.md。',
    acceptance: '1. weekly-review.md 包含「本周成果」「风险与卡点」「下周计划」三个章节；2. 每条结论附明确依据或责任人；3. 语气简练直接，适合直接同步给团队。',
    team_review_mode: '',
  }),
  Object.freeze({
    id: 'builtin-research-brief',
    builtin: true,
    category: '调研',
    name: '深度调研与方案对比简报',
    goal: '请围绕给定主题整理一份深度调研简报（含核心结论、2-3 个主流方案对比表、落地取舍建议与下一步行动清单），输出 research-brief.md。',
    acceptance: '1. 给出清晰的一句话结论；2. 方案对比表覆盖成本、风险、落地周期与适用场景；3. 标明关键假设与不确定项。',
    team_review_mode: 'review',
  }),
  Object.freeze({
    id: 'builtin-ui-upgrade',
    builtin: true,
    category: '开发',
    name: '页面 / 前端功能改造',
    goal: '请按需求改造指定页面或交互模块，保持现有无障碍与响应速度，输出完整代码改动与自测说明。',
    acceptance: '1. 新交互在桌面和窄屏均无错位；2. 所有新增脚本通过语法检查与单元测试；3. 不破坏原有主流程与路由行为。',
    team_review_mode: 'review_and_decide',
  }),
  Object.freeze({
    id: 'builtin-code-audit',
    builtin: true,
    category: '排障',
    name: '代码审查与排障修复',
    goal: '请定位并修复指定模块的缺陷或竞态问题，列出根因分析、最小可回退修改方案及新增回归用例。',
    acceptance: '1. 附可复现的根因说明；2. 修复改动聚焦且无副作用；3. 回归测试覆盖修复点及边界情况并全部通过。',
    team_review_mode: 'review',
  }),
]);

export function extractCloneConfig(row) {
  if (!row || typeof row !== 'object') return null;
  const orig = row.original_request || {};
  const mandate = row.mandate || row.approval_terms || {};
  const reviewMode = mandate.team_review_mode === 'adaptive_review' ? '' : (mandate.team_review_mode || '');
  const selections = mandate.execution_profile?.selections || null;
  const rawName = String(orig.name || row.summary || '').trim();
  const originalGoal = String(orig.goal || orig.text || row.goal_contract?.goal_statement || '').trim();
  const referenceStart = originalGoal.lastIndexOf('\n\n' + LOCAL_REF_BLOCK_HEADING + '\n- ');
  const clonedName = rawName ? (rawName.length <= 74 ? rawName + '（再来一单）' : rawName.slice(0, 74) + '（续）') : '';
  return {
    name: clonedName,
    goal: referenceStart < 0 ? originalGoal : originalGoal.slice(0, referenceStart).trim(),
    acceptance: String(orig.acceptance || row.workbench_acceptance || row.workbench_request?.acceptance || '').trim(),
    team_review_mode: ['review', 'review_and_decide'].includes(reviewMode) ? reviewMode : '',
    team_roles: selections ? structuredClone(selections) : null,
  };
}

export function createTemplateStore({
  request,
  config,
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
} = {}) {
  let custom = [];
  let version = 0;
  let loaded = false;

  const readLocal = () => {
    try {
      const raw = storage?.getItem?.(TEMPLATE_STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  };

  const writeLocal = list => {
    try { storage?.setItem?.(TEMPLATE_STORAGE_KEY, JSON.stringify(list)); } catch {}
  };

  custom = readLocal();

  function adoptSnapshot(snapshot) {
    if (!Array.isArray(snapshot?.templates) || !Number.isSafeInteger(snapshot.version) || snapshot.version < version) return;
    custom = snapshot.templates;
    version = snapshot.version;
    writeLocal(custom);
  }

  async function load() {
    if (!request || !config?.templatesEndpoint) {
      loaded = true;
      return custom;
    }
    try {
      const res = await request(config.templatesEndpoint);
      adoptSnapshot(res);
      loaded = true;
    } catch {
      // 离线或旧后端时退回 localStorage 缓存
      if (!loaded) custom = readLocal();
      loaded = true;
    }
    return custom;
  }

  async function saveAll(nextList) {
    if (!request || !config?.apiPrefix) {
      custom = nextList;
      writeLocal(custom);
      return { ok: true, templates: custom };
    }
    try {
      const res = await request(outerCommandUrl(config, 'save_templates'), {
        templates: nextList,
        expected_version: version,
      });
      adoptSnapshot(res);
      return res;
    } catch (error) {
      if (error?.status === 409 && error.payload?.conflict === true) adoptSnapshot(error.payload);
      throw error;
    }
  }

  async function addTemplate(tpl) {
    if (!loaded) await load();
    const id = 'tpl-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 6);
    const next = [...custom, {
      id,
      name: String(tpl.name || '').trim().slice(0, 60),
      category: String(tpl.category || '自定义').trim().slice(0, 24) || '自定义',
      goal: String(tpl.goal || '').trim().slice(0, 4000),
      acceptance: String(tpl.acceptance || '').trim().slice(0, 3000),
      team_review_mode: ['review', 'review_and_decide'].includes(tpl.team_review_mode) ? tpl.team_review_mode : '',
    }];
    return saveAll(next);
  }

  async function removeTemplate(id) {
    if (!loaded) await load();
    const next = custom.filter(item => item.id !== id);
    return saveAll(next);
  }

  return {
    load,
    list: () => [...BUILTIN_TEMPLATES, ...custom],
    customList: () => [...custom],
    addTemplate,
    removeTemplate,
  };
}

export function mountTemplateBar({
  container,
  form,
  store,
  onApplied = () => {},
  reviewModeSelector = '#outer-team-review-mode',
} = {}) {
  if (!container || !form || !store) return null;

  const box = el('div', null, 'goal-template-bar');
  const header = el('div', null, 'goal-template-head');
  header.append(el('span', '快捷模板', 'goal-template-label'));
  const saveBtn = button('＋ 存为模板', handleSave, 'goal-template-save');
  saveBtn.id = 'outer-save-template-btn';
  header.append(saveBtn);
  const pills = el('div', null, 'goal-template-pills');
  const status = el('p', '', 'goal-template-status');
  status.setAttribute('role', 'status');
  box.append(header, pills, status);
  container.replaceChildren(box);

  function applyTemplate(tpl) {
    if (form.elements.name && !form.elements.name.value.trim()) {
      form.elements.name.value = tpl.name;
    } else if (form.elements.name) {
      form.elements.name.value = tpl.name;
    }
    if (form.elements.goal) form.elements.goal.value = tpl.goal;
    if (form.elements.acceptance) form.elements.acceptance.value = tpl.acceptance || '';
    const modeSelect = form.querySelector(reviewModeSelector);
    if (modeSelect && tpl.team_review_mode !== undefined) {
      modeSelect.value = tpl.team_review_mode || '';
    }
    status.textContent = `已套用模板「${tpl.name}」，可按需修改后勾选发送许可提交。`;
    onApplied(tpl);
  }

  async function handleSave() {
    const goal = form.elements.goal?.value.trim() || '';
    if (!goal) {
      status.textContent = '先填写工单目标，再保存为快捷模板。';
      form.elements.goal?.focus();
      return;
    }
    const name = form.elements.name?.value.trim() || goal.slice(0, 24);
    const acceptance = form.elements.acceptance?.value.trim() || '';
    const team_review_mode = form.querySelector(reviewModeSelector)?.value || '';
    saveBtn.disabled = true;
    try {
      await store.addTemplate({ name, goal, acceptance, team_review_mode, category: '自定义' });
      status.textContent = `已保存模板「${name}」。`;
      render();
    } catch (error) {
      status.textContent = error.message || '保存模板失败，请稍后重试。';
      if (error?.status === 409 && error.payload?.conflict === true) render();
    } finally {
      saveBtn.disabled = false;
    }
  }

  function render() {
    pills.replaceChildren();
    for (const tpl of store.list()) {
      const chip = el('span', null, 'goal-template-chip' + (tpl.builtin ? '' : ' is-custom'));
      const pick = button(`${tpl.category ? tpl.category + ' · ' : ''}${tpl.name}`, () => applyTemplate(tpl), 'goal-template-pick');
      pick.dataset.templateId = tpl.id;
      chip.append(pick);
      if (!tpl.builtin) {
        const del = button('×', async () => {
          del.disabled = true;
          try {
            await store.removeTemplate(tpl.id);
            status.textContent = `已删除模板「${tpl.name}」。`;
            render();
          } catch (error) {
            status.textContent = error.message || '删除模板失败。';
            if (error?.status === 409 && error.payload?.conflict === true) render();
            else del.disabled = false;
          }
        }, 'goal-template-del');
        del.setAttribute('aria-label', '删除模板 ' + tpl.name);
        chip.append(del);
      }
      pills.append(chip);
    }
  }

  render();
  store.load().then(() => render()).catch(() => {});
  return { render, applyTemplate, refresh: () => store.load().then(() => render()) };
}
