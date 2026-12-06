// 「多 Agent 运行中枢」：置顶展示 AGY SuperAgent 四核编排状态与旁路管家建议，下方展示近 7/30/90 天小队复盘统计看板。

import { button, details, el } from './dom_helpers.js';

const READ_TIMEOUT_MS = 15000;

const MODE_LABELS = {
  single_shot_preflight: '前置单发',
  horizontal_parallel: '横向并行',
  shadow_concurrent: '影子并跑',
  async_background: '旁路异步',
};

function pct(rate) {
  if (typeof rate !== 'number' || Number.isNaN(rate)) return '—';
  return Math.round(rate * 100) + '%';
}

function duration(seconds) {
  if (typeof seconds !== 'number' || Number.isNaN(seconds)) return '—';
  if (seconds < 60) return `${Math.round(seconds)} 秒`;
  const mins = Math.floor(seconds / 60);
  const rem = Math.round(seconds % 60);
  return rem ? `${mins} 分 ${rem} 秒` : `${mins} 分钟`;
}

function tokensText(total, reported, all) {
  if (!total && !reported) return '未上报';
  const base = total.toLocaleString('zh-CN');
  if (all > 0 && reported < all) return `${base}（${reported}/${all} 轮已报）`;
  return base;
}

export function mountTeamStatsPanel({
  container,
  request,
  config,
  getDefaultsVersion = () => 0,
  onDefaultsChanged = null,
  confirmFn = typeof confirm === 'function' ? confirm : null,
} = {}) {
  if (!container || !request) return null;

  let days = 30;
  let statsRead;
  let agyRead;
  let stewardRead;
  let stewardFeedbackMessage = '';
  let stewardActing = false;

  const section = el('section', null, 'goal-team-stats');
  section.id = 'goal-team-stats-panel';

  const agyHost = el('div', null, 'goal-steward-panel');
  agyHost.id = 'goal-agy-hub-panel';

  const agyCard = el('section', null, 'goal-agy-hub');
  agyCard.setAttribute('aria-label', '双 CLI 引擎状态与四核编排中枢');
  const agyHead = el('div', null, 'goal-agy-head');
  agyHead.append(el('h3', '双 CLI 引擎状态与多 Agent 中枢'));
  const agyStatus = el('div');
  agyStatus.setAttribute('aria-live', 'polite');
  const agyAgents = el('div', null, 'goal-agy-grid');
  agyAgents.hidden = true;
  const stewardBox = el('div', null, 'goal-steward-callout');
  stewardBox.setAttribute('aria-live', 'polite');
  agyHead.append(agyStatus);
  agyCard.append(agyHead);
  const statusEndpoint = config?.runtimeStatusEndpoint || config?.agyStatusEndpoint;
  if (statusEndpoint) agyCard.append(agyAgents);
  if (config?.stewardInsightsEndpoint) agyCard.append(stewardBox);
  if (statusEndpoint || config?.stewardInsightsEndpoint) agyHost.append(agyCard);

  const statsBlock = el('div', null, 'goal-stats-block');
  const header = el('div', null, 'goal-team-stats-head');
  const titleBox = el('div');
  titleBox.append(
    el('h3', '小队效果复盘看板（本机统计）'),
    el('p', '仅统计本机已完成和运行中的团队工单指标，不读取原文或未解锁盲评。', 'goal-muted'),
  );
  const controls = el('div', null, 'goal-actions');
  controls.setAttribute('role', 'group');
  controls.setAttribute('aria-label', '复盘统计周期与刷新');
  const dayButtons = [7, 30, 90].map(value => {
    const btn = button(`近 ${value} 天`, () => {
      if (days === value) return;
      days = value;
      syncButtons();
      return loadStats();
    }, 'quiet');
    btn.dataset.days = String(value);
    return btn;
  });
  const refreshBtn = button('刷新统计', () => load(), 'quiet');
  controls.append(...dayButtons, refreshBtn);
  header.append(titleBox, controls);

  const statusEl = el('p', '正在读取本机统计…', 'goal-muted');
  statusEl.setAttribute('role', 'status');
  const kpiGrid = el('div', null, 'goal-stats-kpis');
  const tableHost = el('div', null, 'goal-stats-tables');

  statsBlock.append(header, statusEl, kpiGrid, tableHost);
  section.append(agyHost, statsBlock);
  container.replaceChildren(section);

  function syncButtons() {
    for (const btn of dayButtons) {
      btn.setAttribute('aria-pressed', String(Number(btn.dataset.days) === days));
    }
  }

  function render(data) {
    const s = data?.summary || {};
    if (!s.total_tickets) {
      statusEl.textContent = `近 ${data?.window_days || days} 天还没有可统计的团队工单记录。`;
      return;
    }
    statusEl.textContent = `近 ${data.window_days} 天共统计 ${s.total_tickets} 张工单（已完成 ${s.completed_tickets} 张）。`;

    const kpis = [
      ['一次通过率', pct(s.first_pass_rate), `${s.first_pass_tickets || 0}/${s.completed_tickets || 0} 张免返修通过`],
      ['平均执行耗时', duration(s.avg_elapsed_seconds), `平均返修 ${s.avg_repair_rounds ?? '—'} 轮`],
      ['小错快修拦截', `${s.local_fast_repairs_saved || 0} 次`, '局部小错直接退回快修，未惊动外层协调'],
      ['已上报 Token', tokensText(s.total_tokens || 0, s.token_reported_calls || 0, s.total_role_calls || 0),
        `共登记 ${s.total_role_calls || 0} 轮角色调用`],
    ];
    for (const [label, value, hint] of kpis) {
      const card = el('article', null, 'goal-stats-kpi');
      card.append(el('span', label, 'goal-stats-kpi-label'), el('strong', value, 'goal-stats-kpi-val'), el('small', hint, 'goal-muted'));
      kpiGrid.append(card);
    }

    if (Array.isArray(data.combos) && data.combos.length) {
      const table = el('table', null, 'goal-stats-table');
      const thead = el('thead');
      const headRow = el('tr');
      for (const col of ['模型组合', '工单数（完成）', '一次通过率', '平均耗时', '平均返修', '已上报 Token']) {
        headRow.append(el('th', col));
      }
      thead.append(headRow);
      const tbody = el('tbody');
      for (const combo of data.combos) {
        const tr = el('tr');
        tr.append(
          el('td', combo.label, 'goal-stats-model'),
          el('td', `${combo.tickets}（${combo.completed}）`),
          el('td', pct(combo.first_pass_rate)),
          el('td', duration(combo.avg_elapsed_seconds)),
          el('td', combo.avg_repair_rounds == null ? '—' : `${combo.avg_repair_rounds} 轮`),
          el('td', tokensText(combo.total_tokens || 0, combo.token_reported_calls || 0, combo.total_role_calls || 0)),
        );
        tbody.append(tr);
      }
      table.append(thead, tbody);
      tableHost.append(table);
    }

    if (Array.isArray(data.roles) && data.roles.length) {
      const roleDetails = details(`按角色与模型明细（${data.roles.length} 组）`, 'team-stats-roles');
      const rTable = el('table', null, 'goal-stats-table');
      const rHead = el('thead');
      const rRow = el('tr');
      for (const col of ['角色', '模型', '调用轮次', '平均单轮耗时', '已上报 Token']) {
        rRow.append(el('th', col));
      }
      rHead.append(rRow);
      const rBody = el('tbody');
      for (const item of data.roles) {
        const tr = el('tr');
        tr.append(
          el('td', item.role_label || item.role),
          el('td', item.model_label || item.model, 'goal-stats-model'),
          el('td', `${item.completed_calls}/${item.calls}`),
          el('td', item.avg_duration_ms == null ? '—' : `${(item.avg_duration_ms / 1000).toFixed(1)} 秒`),
          el('td', tokensText(item.total_tokens || 0, item.token_reported_calls || 0, item.calls || 0)),
        );
        rBody.append(tr);
      }
      rTable.append(rHead, rBody);
      roleDetails.append(rTable);
      tableHost.append(roleDetails);
    }
  }

  function renderAgy(agy) {
    const online = agy.live_orchestration_enabled === true;
    if (agy.drivers && typeof agy.drivers === 'object') {
      const bar = el('div', null, 'dual-cli-bar');
      for (const drv of Object.values(agy.drivers)) {
        const pill = el('span', null, `dual-cli-pill ${drv.available ? 'is-online' : 'is-offline'}`);
        const count = Object.keys(drv.models || {}).length;
        const signBadge = drv.signed_verified === true ? ' · Apple 签名已核验' : '';
        const stateText = drv.available
          ? `在线 · ${count} 模型 · 免 API Key${signBadge}`
          : (drv.installed ? '已安装 · 待登录' : '未检测到');
        pill.append(el('strong', drv.label || drv.runtime), el('span', ` ${stateText}`));
        bar.append(pill);
      }
      agyStatus.replaceChildren(
        el('p', online ? '双 CLI 平权就绪 · 任意 Agent 可自由切换 Codex / Antigravity' : '本机确定性模式 · 未检测到可用 CLI', 'goal-agy-status'),
        bar,
        el('p', agy.setup_hint || '', 'goal-muted'),
      );
    } else {
      const cliStatus = agy.agy_cli_available === true
        ? 'Google Antigravity CLI 已验证可用。'
        : (agy.agy_cli_detected === true
          ? '已找到 Google Antigravity CLI。账号和出站隔离待验证。'
          : '未检测到 Google Antigravity CLI。');
      const sdkStatus = agy.sdk_installed ? ` 本机已安装 AGY SDK${agy.sdk_version ? ` ${agy.sdk_version}` : ''}。` : '';
      agyStatus.replaceChildren(
        el('p', online ? '在线编排已启用' : '离线锁定 · 工作台在本机整理决策板', 'goal-agy-status'),
        el('p', cliStatus + sdkStatus, 'goal-muted'),
      );
    }
    for (const agent of Array.isArray(agy.agents) ? agy.agents : []) {
      const item = el('article', null, 'goal-agy-card');
      const modeText = Object.hasOwn(MODE_LABELS, agent.execution_mode)
        ? MODE_LABELS[agent.execution_mode]
        : agent.execution_mode;
      const top = el('div', null, 'goal-agy-card-head');
      top.append(el('strong', agent.name), el('span', modeText, 'goal-agy-mode'));
      item.append(top, el('p', agent.summary, 'goal-muted'));
      agyAgents.append(item);
    }
    agyAgents.hidden = !agyAgents.children.length;
  }

  async function actOnInsight(insight, action, feedbackEl) {
    const endpoint = config?.applyStewardInsightEndpoint;
    if (!endpoint || stewardActing) return;
    const payload = { insight_id: insight.insight_id || 'restore-all', action };
    if (action === 'apply') {
      const explicitPreset = typeof insight.preset_id === 'string' && ['all_codex', 'all_antigravity', 'cross_vendor'].includes(insight.preset_id)
        ? insight.preset_id
        : '';
      const combo = String(insight.payload?.recommended_combo || insight.title || '').toLowerCase();
      const presetId = explicitPreset || (
        combo.includes('gemini') || combo.includes('antigravity') || combo.includes('agy')
          ? (combo.includes('gpt') || combo.includes('codex') || combo.includes('混搭') ? 'cross_vendor' : 'all_antigravity')
          : 'all_codex'
      );
      const presetLabels = {
        all_codex: '全 Codex',
        all_antigravity: '全 Antigravity（Ultra 5x）',
        cross_vendor: '跨软件混搭（AGY 执行 + Codex 复核）',
      };
      if (confirmFn && !confirmFn(`确认按管家建议更新本机默认小队配置（预设：${presetLabels[presetId] || presetId}）？仅影响后续新建工单。`)) return;
      payload.preset_id = presetId;
      payload.expected_version = Number(getDefaultsVersion() || 0);
    }
    stewardActing = true;
    const actionButtons = [...stewardBox.querySelectorAll('button')];
    for (const btn of actionButtons) btn.disabled = true;
    if (feedbackEl) feedbackEl.textContent = '正在处理…';
    stewardFeedbackMessage = '';
    try {
      const result = await request(endpoint, payload);
      if (action === 'apply') {
        onDefaultsChanged?.(result);
        stewardFeedbackMessage = '已按建议更新本机默认分工。';
      } else if (action === 'dismiss') {
        stewardFeedbackMessage = '已暂不处理该建议，可随时恢复显示。';
      } else if (action === 'restore') {
        stewardFeedbackMessage = '已恢复显示管家优化建议。';
      }
      await loadSteward();
    } catch (error) {
      stewardFeedbackMessage = '';
      if (error?.status === 409 && error?.payload && 'saved_defaults' in error.payload) {
        onDefaultsChanged?.(error.payload);
      }
      if (feedbackEl) feedbackEl.textContent = error?.message || '操作失败，请刷新重试。';
    } finally {
      stewardActing = false;
      for (const btn of actionButtons) btn.disabled = false;
    }
  }

  function renderSteward(steward) {
    const insights = Array.isArray(steward.insights) ? steward.insights : [];
    const dismissedCount = Number(steward.dismissed_count || 0);
    const canAct = Boolean(config?.applyStewardInsightEndpoint);
    const feedbackEl = el('p', stewardFeedbackMessage, 'goal-muted steward-action-feedback');
    feedbackEl.setAttribute('aria-live', 'polite');
    if (!insights.length) {
      const nodes = [el('p', '旁路管家已连接本机复盘账本，积累更多退回批注或模型组合对照后会自动生成优化建议。', 'goal-muted')];
      if (canAct && dismissedCount > 0) {
        nodes.push(button(`恢复已暂不处理的 ${dismissedCount} 条建议`, () => actOnInsight({}, 'restore', feedbackEl), 'steward-restore-btn'));
      }
      nodes.push(feedbackEl);
      stewardBox.replaceChildren(...nodes);
      return;
    }
    const ul = el('ul');
    for (const item of insights) {
      const li = el('li', null, 'steward-insight-row');
      const copy = el('div', null, 'steward-insight-copy');
      copy.append(el('strong', item.title), el('span', ` — ${item.rationale}`));
      li.append(copy);
      if (canAct && item.insight_id) {
        const actions = el('div', null, 'steward-item-actions');
        if (item.kind === 'routing_optimization') {
          actions.append(button('采纳推荐路由', () => actOnInsight(item, 'apply', feedbackEl), 'steward-apply-btn'));
        }
        actions.append(button('暂不处理', () => actOnInsight(item, 'dismiss', feedbackEl), 'steward-dismiss-btn'));
        li.append(actions);
      }
      ul.append(li);
    }
    stewardBox.classList.add('has-insights');
    const children = [el('h4', `旁路管家提炼的 ${insights.length} 条优化建议`), ul];
    if (canAct && dismissedCount > 0) {
      children.push(button(`恢复已暂不处理的 ${dismissedCount} 条建议`, () => actOnInsight({}, 'restore', feedbackEl), 'steward-restore-btn'));
    }
    children.push(feedbackEl);
    stewardBox.replaceChildren(...children);
  }

  async function read(path, controller) {
    const { signal } = controller;
    const timeout = setTimeout(() => controller.abort(), READ_TIMEOUT_MS);
    const aborted = new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
    try {
      return await Promise.race([aborted, request(path, undefined, { signal })]);
    } finally {
      clearTimeout(timeout);
    }
  }

  function mounted() {
    return section.isConnected && container.contains(section);
  }

  async function loadStats() {
    statsRead?.abort();
    const controller = statsRead = new AbortController();
    const windowDays = days;
    const current = () => controller === statsRead && mounted();
    refreshBtn.disabled = true;
    statusEl.textContent = `正在读取近 ${windowDays} 天的本机统计…`;
    kpiGrid.replaceChildren();
    tableHost.replaceChildren();
    const base = config?.teamStatsEndpoint || '/api/outer/team-stats';
    try {
      const data = await read(`${base}?days=${windowDays}`, controller);
      if (current()) render(data);
    } catch {
      if (current()) statusEl.textContent = `暂时无法读取近 ${windowDays} 天的本机统计，请刷新重试。`;
    } finally {
      if (current()) refreshBtn.disabled = false;
    }
  }

  async function loadAgy() {
    if (!statusEndpoint) return;
    agyRead?.abort();
    const controller = agyRead = new AbortController();
    agyAgents.replaceChildren();
    agyAgents.hidden = true;
    agyStatus.replaceChildren(el('p', '正在读取四核编排状态…', 'goal-muted'));
    try {
      const data = await read(statusEndpoint, controller);
      if (controller === agyRead && mounted()) renderAgy(data);
    } catch {
      if (controller === agyRead && mounted()) agyStatus.replaceChildren(el('p', '暂时无法读取四核编排状态。', 'goal-muted'));
    }
  }

  async function loadSteward() {
    if (!config?.stewardInsightsEndpoint) return;
    stewardRead?.abort();
    const controller = stewardRead = new AbortController();
    stewardBox.classList.remove('has-insights');
    stewardBox.replaceChildren(el('p', '正在读取旁路管家建议…', 'goal-muted'));
    try {
      const data = await read(config.stewardInsightsEndpoint, controller);
      if (controller === stewardRead && mounted()) renderSteward(data);
    } catch {
      if (controller === stewardRead && mounted()) stewardBox.replaceChildren(el('p', '暂时无法读取旁路管家建议。', 'goal-muted'));
    }
  }

  function load() {
    stewardFeedbackMessage = '';
    return Promise.all([loadStats(), loadAgy(), loadSteward()]);
  }

  syncButtons();
  load();
  return { load };
}
