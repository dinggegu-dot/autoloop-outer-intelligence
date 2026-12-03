// 「多 Agent 运行中枢」：置顶展示 AGY SuperAgent 四核编排状态与旁路管家建议，下方展示近 7/30/90 天小队复盘统计看板。

import { button, details, el } from './dom_helpers.js';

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
} = {}) {
  if (!container || !request) return null;

  let days = 30;
  let loadVersion = 0;

  const section = el('section', null, 'goal-team-stats');
  section.id = 'goal-team-stats-panel';

  const agyHost = el('div', null, 'goal-steward-panel');
  agyHost.id = 'goal-agy-hub-panel';

  const statsBlock = el('div', null, 'goal-stats-block');
  const header = el('div', null, 'goal-team-stats-head');
  const titleBox = el('div');
  titleBox.append(
    el('h3', '小队效果复盘看板（本机统计）'),
    el('p', '仅统计本机已完成和运行中的团队工单指标，不读取原文或未解锁盲评。', 'goal-muted'),
  );
  const controls = el('div', null, 'goal-actions');
  const dayButtons = [7, 30, 90].map(value => {
    const btn = button(`近 ${value} 天`, () => { days = value; syncButtons(); load(); }, 'quiet');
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
    kpiGrid.replaceChildren();
    tableHost.replaceChildren();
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
          el('td', combo.label),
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
          el('td', item.model_label || item.model),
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

  function renderAgyAndSteward(agy, steward) {
    agyHost.replaceChildren();
    if (!agy && !steward) return;
    const card = el('section', null, 'goal-agy-hub');
    card.setAttribute('aria-label', 'AGY SuperAgent 四核编排状态与旁路管家建议');
    const head = el('div', null, 'goal-agy-head');
    head.append(el('h3', 'AGY SuperAgent 四核编排状态与旁路管家建议'));
    if (agy) {
      const badge = agy.agy_cli_detected === true
        ? '已找到 Google Antigravity CLI。账号和出站隔离待验证，工作台在本机整理决策板。'
        : (agy.sdk_installed
          ? `本机已安装 AGY SDK ${agy.sdk_version || ''}。当前工作台在本机整理决策板。`
          : '当前工作台使用本机决策板，Antigravity CLI 与 AGY SDK 适配器可在独立环境验证。');
      head.append(el('p', badge, 'goal-muted'));
    }
    card.append(head);

    if (Array.isArray(agy?.agents) && agy.agents.length) {
      const grid = el('div', null, 'goal-agy-grid');
      for (const agent of agy.agents) {
        const item = el('article', null, 'goal-agy-card');
        const modeText = MODE_LABELS[agent.execution_mode] || agent.execution_mode;
        const top = el('div', null, 'goal-agy-card-head');
        top.append(
          el('strong', agent.name),
          el('span', modeText, 'goal-agy-mode'),
        );
        item.append(top, el('p', agent.summary, 'goal-muted'));
        grid.append(item);
      }
      card.append(grid);
    }

    const insights = Array.isArray(steward?.insights) ? steward.insights : [];
    const stewardBox = el('div', null, 'goal-steward-callout' + (insights.length ? ' has-insights' : ''));
    if (insights.length) {
      stewardBox.append(el('h4', `旁路管家提炼的 ${insights.length} 条优化建议`));
      const ul = el('ul');
      for (const item of insights) {
        const li = el('li');
        li.append(el('strong', item.title), el('span', ` — ${item.rationale}`));
        ul.append(li);
      }
      stewardBox.append(ul);
    } else if (steward) {
      stewardBox.append(el('p', '旁路管家已连接本机复盘账本，积累更多退回批注或模型组合对照后会自动生成优化建议。', 'goal-muted'));
    }
    if (stewardBox.children.length) card.append(stewardBox);
    agyHost.append(card);
  }

  async function load() {
    const pass = ++loadVersion;
    const current = () => pass === loadVersion && section.isConnected && container.contains(section);
    refreshBtn.disabled = true;
    const base = config?.teamStatsEndpoint || '/api/outer/team-stats';
    try {
      const data = await request(`${base}?days=${days}`);
      if (!current()) return;
      render(data);
      if (config?.agyStatusEndpoint || config?.stewardInsightsEndpoint) {
        const [agyRes, stewardRes] = await Promise.all([
          config?.agyStatusEndpoint ? request(config.agyStatusEndpoint).catch(() => null) : Promise.resolve(null),
          config?.stewardInsightsEndpoint ? request(config.stewardInsightsEndpoint).catch(() => null) : Promise.resolve(null),
        ]);
        if (current()) renderAgyAndSteward(agyRes, stewardRes);
      }
    } catch (error) {
      if (current()) statusEl.textContent = error.message || '暂时无法读取小队统计，请稍后重试。';
    } finally {
      if (current()) refreshBtn.disabled = false;
    }
  }

  syncButtons();
  load();
  return { load };
}
