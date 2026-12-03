// 正式工作台壳体 DOM 增强模块：替代 prepare_formal_canary.py 中十几处脆弱的 HTML 字符串替换。

function make(doc, tag, attrs = {}, children = []) {
  const node = doc.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'text') node.textContent = v;
    else if (k === 'id') node.id = String(v);
    else if (k === 'className') node.className = v;
    else if (k === 'hidden') node.hidden = Boolean(v);
    else if (k === 'checked') node.checked = Boolean(v);
    else if (k === 'disabled') node.disabled = Boolean(v);
    else node.setAttribute(k, String(v));
  }
  for (const child of children) {
    if (child != null) node.append(typeof child === 'string' ? doc.createTextNode(child) : child);
  }
  return node;
}

export function mountFormalShellDom(doc = document) {
  // 1) 侧边栏「全部工单」入口、精简主导航（工作台 / 全部工单 / Agent 中枢 / 知识库）与「历史归档」收纳
  const navTasks = doc.querySelector('.nav-item[data-view="tasks"]');
  if (navTasks && !doc.getElementById('nav-team-ledger')) {
    const ledgerBtn = make(doc, 'button', {
      className: 'nav-item',
      id: 'nav-team-ledger',
      'data-team-ledger': '',
      'aria-label': '全部工单',
      title: '全部工单',
      hidden: true,
    }, [
      make(doc, 'span', { className: 'nav-icon', text: '☰' }),
      ' ',
      make(doc, 'span', { className: 'nav-ledger-full', text: '全部工单' }),
      make(doc, 'span', { className: 'nav-ledger-compact', text: '工单' }),
      ' ',
      make(doc, 'span', { className: 'nav-count', id: 'nav-team-count', hidden: true, text: '—' }),
    ]);
    navTasks.after(ledgerBtn);
  }
  const navAgents = doc.querySelector('.nav-item[data-view="agents"]');
  if (navAgents && !navAgents.querySelector('.nav-agents-full')) {
    navAgents.setAttribute('aria-label', 'Agent 中枢');
    const icon = navAgents.querySelector('.nav-icon');
    navAgents.replaceChildren(
      icon || make(doc, 'span', { className: 'nav-icon', text: '♟' }),
      ' ',
      make(doc, 'span', { className: 'nav-agents-full', text: 'Agent 中枢' }),
      make(doc, 'span', { className: 'nav-agents-compact', text: '中枢' }),
    );
  }
  const navApprovals = doc.querySelector('.nav-item[data-view="approvals"]');
  if (navApprovals && !navApprovals.querySelector('.nav-approvals-full')) {
    navApprovals.setAttribute('aria-label', '普通工单审批');
    const icon = navApprovals.querySelector('.nav-icon');
    const badge = navApprovals.querySelector('#nav-attention');
    navApprovals.replaceChildren(
      icon || make(doc, 'span', { className: 'nav-icon', text: '?' }),
      ' ',
      make(doc, 'span', { className: 'nav-approvals-full', text: '普通工单审批' }),
      make(doc, 'span', { className: 'nav-approvals-compact', text: '旧审批' }),
      ' ',
      badge || make(doc, 'span', { className: 'nav-count red', id: 'nav-attention', text: '—' }),
    );
  }
  const navActivity = doc.querySelector('.nav-item[data-view="activity"]');
  const navOverview = doc.querySelector('.nav-item[data-view="overview"]');
  const legacyNavItems = [navApprovals, navActivity, navOverview].filter(Boolean);
  const navContainer = navTasks?.parentNode || legacyNavItems[0]?.parentNode;
  if (navContainer && legacyNavItems.length && !doc.getElementById('nav-legacy-archive')) {
    const archiveList = make(doc, 'div', { className: 'nav-archive-list' });
    const archiveBox = make(doc, 'details', {
      id: 'nav-legacy-archive',
      className: 'nav-archive',
    }, [
      make(doc, 'summary', { className: 'nav-archive-summary', text: '历史归档' }),
      archiveList,
    ]);
    for (const item of legacyNavItems) {
      item.remove?.();
      archiveList.append(item);
    }
    navContainer.append(archiveBox);
  }

  // 2) 首页顶部紧凑摘要条
  const subtitle = doc.getElementById('page-subtitle');
  if (subtitle && !doc.getElementById('desk-summary-strip')) {
    const pill = (kind, label, statId) => make(doc, 'button', {
      type: 'button',
      className: 'desk-stat-pill is-' + kind,
      'data-summary-action': kind,
    }, [
      make(doc, 'span', { className: 'desk-stat-dot', 'aria-hidden': 'true' }),
      label + ' ',
      make(doc, 'strong', { id: statId, text: '0' }),
    ]);
    const strip = make(doc, 'div', {
      id: 'desk-summary-strip',
      className: 'desk-summary-strip',
      'aria-label': '工单概览',
      hidden: true,
    }, [
      pill('decision', '待我决定', 'desk-stat-decision'),
      pill('flight', '团队推进中', 'desk-stat-flight'),
      pill('delivery', '团队已交付', 'desk-stat-delivery'),
    ]);
    subtitle.after(strip);
  }

  // 3) 首页待我决定队列、切换筛选栏、团队工单队列、同壳舞台容器
  const liveTasks = doc.getElementById('live-tasks');
  if (liveTasks && !doc.getElementById('formal-home-decisions')) {
    const stage = make(doc, 'section', {
      id: 'formal-goal-stage',
      className: 'goal-stage',
      'aria-label': '团队工单视图',
      hidden: true,
    });
    const decisions = make(doc, 'section', {
      id: 'formal-home-decisions',
      className: 'goal-team goal-home',
      'aria-labelledby': 'formal-home-decisions-title',
      hidden: true,
    }, [
      make(doc, 'div', { className: 'goal-queue-title' }, [
        make(doc, 'h2', { id: 'formal-home-decisions-title', tabindex: '-1', text: '待我决定' }),
        make(doc, 'span', { className: 'goal-count', hidden: true }),
      ]),
      make(doc, 'p', { className: 'goal-connection', id: 'formal-home-ordinary-status', role: 'status', text: '正在读取普通工单待办。' }),
      make(doc, 'p', { className: 'goal-connection', id: 'formal-home-codex-status', role: 'status', text: '正在读取团队工单待办。' }),
      make(doc, 'p', { className: 'goal-connection', id: 'formal-home-team-receipt', role: 'status' }),
      make(doc, 'button', { type: 'button', className: 'goal-button', hidden: true, text: '重新读取团队工单' }),
      make(doc, 'ul', { className: 'goal-home-list', hidden: true }),
      make(doc, 'details', { className: 'desk-more-decisions', hidden: true }, [
        make(doc, 'summary'),
        make(doc, 'ul', { className: 'goal-home-list' }),
      ]),
      make(doc, 'p', { className: 'goal-empty', hidden: true, text: '当前没有需要你决定的工单。' }),
    ]);

    const orderSwitch = make(doc, 'nav', {
      id: 'desk-order-switch',
      'aria-label': '选择工单列表',
      hidden: true,
    }, [
      make(doc, 'div', { className: 'desk-switch-pills' }, [
        make(doc, 'button', { type: 'button', 'data-desk-list': 'team', 'aria-pressed': 'true', 'aria-controls': 'formal-goal-home', text: '多 Agent 工单' }),
        make(doc, 'button', { type: 'button', 'data-desk-list': 'ordinary', 'aria-pressed': 'false', 'aria-controls': 'live-tasks', text: '历史普通单' }),
      ]),
      make(doc, 'input', {
        type: 'search',
        id: 'desk-home-search',
        className: 'desk-home-search',
        placeholder: '筛选标题或工单号…',
        'aria-label': '筛选工单标题或工单号',
      }),
      make(doc, 'a', { href: '/workbench', id: 'desk-open-ledger', className: 'desk-ledger-link' }, [
        '全部工单 ',
        make(doc, 'span', { 'aria-hidden': 'true', text: '›' }),
      ]),
    ]);

    const goalHome = make(doc, 'section', {
      id: 'formal-goal-home',
      className: 'goal-team goal-home',
      'aria-labelledby': 'formal-goal-home-title',
      hidden: true,
    }, [
      make(doc, 'h2', { id: 'formal-goal-home-title', tabindex: '-1', text: '团队工单' }),
      make(doc, 'div', { className: 'goal-home-groups' }),
      make(doc, 'nav', { className: 'goal-actions', 'aria-label': '其他团队工单', hidden: true }, [
        make(doc, 'a', { className: 'goal-button', href: '/workbench?station=dock', 'data-station': 'dock', hidden: true, text: '已暂停或取消' }),
        make(doc, 'a', { className: 'goal-button', href: '/workbench?station=unknown', 'data-station': 'unknown', hidden: true, text: '待核对' }),
      ]),
    ]);

    liveTasks.before(stage, decisions, orderSwitch, goalHome);
  }

  // 4) 审批页团队工单入口 + 导航文案规范
  const histApproval = doc.getElementById('historical-approval-panel');
  if (histApproval && !doc.getElementById('formal-goal-approvals')) {
    const goalApprovals = make(doc, 'section', {
      id: 'formal-goal-approvals',
      className: 'goal-team goal-home',
      'aria-labelledby': 'formal-goal-approvals-title',
      hidden: true,
    }, [
      make(doc, 'div', { className: 'goal-home-header' }, [
        make(doc, 'h2', { id: 'formal-goal-approvals-title', text: '团队工单' }),
        make(doc, 'a', { className: 'goal-button', href: '/workbench?station=decision', text: '查看待决定的团队工单' }),
      ]),
      make(doc, 'p', { className: 'goal-connection', role: 'status' }),
    ]);
    histApproval.before(goalApprovals);
  }
  const gameOpen = doc.getElementById('game-open');
  if (gameOpen?.parentElement && gameOpen.parentElement.firstChild?.nodeType === 3) {
    gameOpen.parentElement.firstChild.textContent = '普通工单审批 ';
  }
  const notifBtn = doc.querySelector('.notification-button[data-view="approvals"]');
  if (notifBtn) notifBtn.setAttribute('aria-label', '查看普通工单审批');

  // 5) 多 Agent 运行中枢（四核状态与管家建议置顶 -> 近 30 天效果复盘 -> 可折叠默认分工与模型配置）
  const liveAgents = doc.getElementById('live-agents');
  if (liveAgents && !doc.getElementById('formal-default-team')) {
    const defaultPanel = make(doc, 'section', {
      className: 'panel full-panel',
      id: 'formal-default-team',
      hidden: true,
    }, [
      make(doc, 'h2', { text: '多 Agent 运行中枢' }),
      make(doc, 'p', {
        className: 'view-intro',
        text: '聚焦四核 SuperAgent 状态、旁路管家建议与近 30 天执行复盘；默认角色与模型配置收拢在下方按需调整。',
      }),
      make(doc, 'div', { id: 'formal-team-stats-anchor' }),
      make(doc, 'details', {
        id: 'formal-team-config-details',
        className: 'agent-hub-config',
      }, [
        make(doc, 'summary', { className: 'agent-hub-config-summary' }, [
          make(doc, 'strong', { text: '默认分工与模型配置' }),
          make(doc, 'span', {
            id: 'formal-default-team-summary',
            className: 'agent-hub-config-meta',
            text: '点击展开调整各角色默认 Agent、模型与推理强度（保存后跨浏览器同步）',
          }),
        ]),
        make(doc, 'div', { className: 'agent-hub-config-body' }, [
          make(doc, 'button', {
            id: 'formal-team-config-retry',
            type: 'button',
            className: 'secondary-button',
            text: '重新读取配置',
            hidden: true,
          }),
          make(doc, 'span', { id: 'formal-default-team-anchor', hidden: true }),
        ]),
      ]),
    ]);
    liveAgents.before(defaultPanel);
  }

  // 6) 飞书预览弹窗说明更新
  const mobileDesc = doc.querySelector('#mobile-dialog .dialog-description');
  if (mobileDesc) {
    mobileDesc.textContent = '要从手机继续处理当前工单，请在工单详情点击「跨端接续」，或直接回复飞书里的原工单卡片。以下是飞书进度卡示意图。';
  }
  const chatDay = doc.querySelector('#mobile-dialog .chat-day');
  if (chatDay) chatDay.textContent = '飞书跨端接续 · 卡片示意图';

  // 7) 新建工单弹窗增强（默认隐去开发试单夹具、摘要条、回退框、团队审稿选项、发送许可、状态与放弃按钮）
  const form = doc.getElementById('draft-form');
  if (form) {
    const params = new URLSearchParams(doc.defaultView?.location.search);
    const devFixtures = params.get('dev') === '1' || params.get('canary_fixtures') === '1';
    if (form.dataset) form.dataset.devFixtures = devFixtures ? 'on' : 'off';
    const dialogDesc = doc.querySelector('#task-dialog .dialog-description');
    if (dialogDesc) dialogDesc.textContent = '只要写下想得到的结果。需要取舍时，多 Agent 团队会带着方案与决策板回来。';
    const goalInput = doc.getElementById('task-goal');
    if (goalInput) goalInput.placeholder = '例如，帮我做一份适合第一次来访的旅行计划。';

    if (!doc.getElementById('outer-template-bar')) {
      const tplAnchor = make(doc, 'div', { id: 'outer-template-bar' });
      const firstLabel = form.querySelector('label');
      if (firstLabel) firstLabel.before(tplAnchor);
      else if (form.firstChild) form.firstChild.before(tplAnchor);
      else form.append(tplAnchor);
    }

    const createOptions = form.querySelector('.create-options');
    if (createOptions && !doc.getElementById('outer-team-summary-bar')) {
      const summaryBar = make(doc, 'div', { id: 'outer-team-summary-bar', hidden: true }, [
        make(doc, 'div', { className: 'outer-team-summary-copy' }, [
          make(doc, 'strong', { id: 'outer-team-summary-title', text: '由工单团队处理 · 默认小队（Sol / Astra）' }),
          make(doc, 'small', { id: 'outer-team-summary-detail', text: '简单直接做，复杂再比较 · 负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra' }),
        ]),
        make(doc, 'button', { type: 'button', id: 'outer-team-summary-edit', className: 'outer-team-summary-edit', text: '调整分工' }),
      ]);
      const fallbackBox = make(doc, 'div', { id: 'outer-team-fallback-box', hidden: true }, [
        make(doc, 'label', { className: 'outer-team-check' }, [
          make(doc, 'input', { type: 'checkbox', id: 'outer-team-use-system-default' }),
          make(doc, 'span', { text: '本单使用系统 Codex 默认分工（负责人/执行者/复核者 Sol，顾问 Astra）' }),
        ]),
        make(doc, 'button', { type: 'button', id: 'outer-team-retry-sync', className: 'outer-team-summary-edit', text: '重新同步本机默认小队' }),
      ]);
      createOptions.before(summaryBar, fallbackBox);
    }

    const optSummary = createOptions?.querySelector('summary');
    if (optSummary) optSummary.textContent = '补充要求与执行设置（选填）';
    const accLabel = form.querySelector('label[for="task-acceptance"]');
    if (accLabel) accLabel.textContent = '已经想好的完成标准（选填）';

    // 清理旧的普通工单 DSH 预设按钮组
    const legacyPresetBtn = form.querySelector('[data-role-preset="codex"]');
    legacyPresetBtn?.closest('.wb-actions')?.remove();

    // 团队审稿与小队分工配置区（放在 #outer-goal-team 勾选框下方）
    const goalTeamCheck = doc.getElementById('outer-goal-team');
    if (goalTeamCheck && !doc.getElementById('outer-team-options')) {
      const teamOptions = make(doc, 'div', { id: 'outer-team-options', hidden: true }, [
        make(doc, 'label', { for: 'outer-team-review-mode', text: '方案比较' }),
        make(doc, 'select', { id: 'outer-team-review-mode' }, [
          make(doc, 'option', { value: '', text: '简单直接做，复杂再比较' }),
          make(doc, 'option', { value: 'review', text: '主动比较双方案，由团队判断' }),
          make(doc, 'option', { value: 'review_and_decide', text: '分步交付，第 2 步请我定方向' }),
        ]),
        make(doc, 'p', { className: 'draft-warning', id: 'outer-team-review-hint', hidden: true, text: '团队分步交付，到第 2 步请你选方向。' }),
        make(doc, 'span', { id: 'outer-team-profile-anchor', hidden: true }),
      ]);
      (goalTeamCheck.closest('label') || goalTeamCheck).after(teamOptions);
    }

    // 发送许可、本机只读参考投放、状态提示与放弃未确认请求按钮
    const taskFormStatus = doc.getElementById('task-form-status');
    if (taskFormStatus && !doc.getElementById('outer-team-settings')) {
      const localRefsAnchor = make(doc, 'div', { id: 'outer-local-refs-anchor' });
      const settings = make(doc, 'div', { id: 'outer-team-settings', hidden: true }, [
        localRefsAnchor,
        make(doc, 'label', { className: 'outer-team-check' }, [
          make(doc, 'input', { type: 'checkbox', id: 'outer-team-consent' }),
          make(doc, 'span', { id: 'outer-team-consent-label', text: '允许把本单填写的名称、目标和完成标准发送给 Codex' }),
        ]),
      ]);
      const intakeStatus = make(doc, 'p', { className: 'draft-warning', id: 'outer-intake-status', role: 'status' });
      const newReqBtn = make(doc, 'button', {
        type: 'button',
        id: 'outer-new-request-btn',
        className: 'secondary-button',
        hidden: true,
        text: '放弃上次未确认请求，发起新登记',
      });
      taskFormStatus.before(settings, intakeStatus, newReqBtn);
    }
  }
}
