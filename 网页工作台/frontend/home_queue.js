// 正式工作台首页队列、摘要条、筛选与同壳团队工单舞台控制器。

import { ENTRY_CONFIG } from './entry_config.js';
import { createOuterStreamClient, outerSnapshotKey } from './sse_client.js';
import { ordinaryHomeList, projectFormalOrdinaryDecisions } from './ticket_projection.js';

export { ordinaryHomeList, projectFormalOrdinaryDecisions };

function summaryText(value) {
  const characters = Array.from(String(value || '').replace(/\s+/g, ' ').trim());
  return characters.length > 140 ? characters.slice(0, 140).join('') + '…' : characters.join('');
}

export const TICKET_ANCHOR_HASHES = new Set([
  'mission', 'decision', 'scope', 'criteria', 'budget', 'progress',
  'checks', 'artifacts', 'blind-review', 'continue', 'versions',
  'feedback', 'revisions', 'outer-history', 'timeline', 'decisions',
]);

export function createLazyCallHistory(placeholder, call, loadOuterModule) {
  let realPanel = null;
  let fallbackBox = null;
  let activeId = '';
  let activeCurrent = () => false;
  let loading = false;
  const clearFallback = () => {
    if (fallbackBox) { fallbackBox.remove(); fallbackBox = null; }
  };
  const showRetry = () => {
    if (!activeCurrent() || !placeholder.isConnected) return;
    clearFallback();
    const box = document.createElement('div');
    box.className = 'goal-call-history-retry';
    const msg = document.createElement('p');
    msg.textContent = '外层调用记录脚本暂时未能加载。';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '重试加载调用记录';
    btn.onclick = () => { btn.disabled = true; loadAndRefresh(activeId, activeCurrent); };
    box.append(msg, btn);
    placeholder.after(box);
    fallbackBox = box;
  };
  const loadAndRefresh = async (id, current) => {
    activeId = id;
    activeCurrent = typeof current === 'function' ? current : () => true;
    if (realPanel) return realPanel.refresh(activeId, activeCurrent);
    if (loading) return;
    loading = true;
    try {
      const mod = await loadOuterModule();
      if (!activeCurrent() || !placeholder.isConnected) return;
      clearFallback();
      if (!realPanel) realPanel = mod.callHistory(placeholder, call);
      return realPanel.refresh(activeId, activeCurrent);
    } catch {
      showRetry();
    } finally {
      loading = false;
    }
  };
  return {
    select(id) { activeId = id; realPanel?.select?.(id); },
    refresh(id, current) { return loadAndRefresh(id, current); },
  };
}

export function mountFormalGoalQueue(decisions, root, renewSession, openOrdinary, options = {}) {
  const approvals = document.getElementById('formal-goal-approvals');
  if (!decisions || !root || !approvals) return null;

  const {
    stageRoot,
    openNewTicket,
    onCloneTicket = null,
    canaryRequest,
    onSearchChange,
    clearOrdinaryFocus,
    navigateView = typeof navigate === 'function' ? navigate : () => {},
    config = ENTRY_CONFIG,
    importModule = url => import(url),
    fetchImpl = (...args) => fetch(...args),
  } = options;

  const assetBase = config.assetBase || '/outer-canary/';
  const draftsEndpoint = config.draftsEndpoint || '/api/outer-canary/drafts';

  const decisionHeading = decisions.querySelector('h2');
  const ordinaryStatus = document.getElementById('formal-home-ordinary-status');
  const codexStatus = document.getElementById('formal-home-codex-status');
  const teamReceipt = document.getElementById('formal-home-team-receipt');
  const decisionCount = decisions.querySelector('.goal-count');
  const decisionList = decisions.querySelector('ul');
  const extraDecisions = decisions.querySelector('.desk-more-decisions');
  const extraLabel = extraDecisions.querySelector('summary');
  const extraList = extraDecisions.querySelector('ul');
  const decisionEmpty = decisions.querySelector('.goal-empty');
  const retry = decisions.querySelector('button');
  const heading = root.querySelector('h2');
  const content = root.querySelector('.goal-home-groups');
  const other = root.querySelector('nav');
  const otherLinks = Array.from(other.querySelectorAll('a')).map(link => ({ link, label: link.textContent }));
  const approvalLink = approvals.querySelector('a');
  const approvalStatus = approvals.querySelector('[role=status]');
  const taskView = root.closest('.view-panel');
  const listSwitch = document.getElementById('desk-order-switch');
  const listButtons = [...listSwitch.querySelectorAll('[data-desk-list]')];
  const ledgerLink = listSwitch.querySelector('a');
  const homeSearch = document.getElementById('desk-home-search');
  const summaryStrip = document.getElementById('desk-summary-strip');
  const statDecision = document.getElementById('desk-stat-decision');
  const statFlight = document.getElementById('desk-stat-flight');
  const statDelivery = document.getElementById('desk-stat-delivery');
  const navLedger = document.getElementById('nav-team-ledger');
  const navTeamCount = document.getElementById('nav-team-count');
  const navTasks = document.querySelector('.nav-item[data-view="tasks"]');
  const breadcrumb = document.getElementById('breadcrumb-current');

  let selectedList = 'team';
  let searchQuery = '';
  let lastDraftsData = null;
  let lastGroups = null;
  let canaryConfirmedEnabled = false;
  let lastOtherCounts = {};
  let projection = null;
  let importAttempt = 0;
  let goalTeamModulePromise = null;
  let outerModuleCache = null;
  let outerImportAttempt = 0;
  let outerModulePromise = null;
  let stagePromise = null;
  let stageApi = null;
  let stageReturnFocus = null;
  let stageNavToken = 0;
  let stageBooting = false;

  const cancelPendingNavigation = () => { ++stageNavToken; };
  const isPlainClick = event => !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && event.button === 0;
  const inStage = () => Boolean(stageRoot && taskView.dataset.deskMode === 'stage');
  const buildStationFallbackUrl = (station = '') => {
    const target = new URL('/workbench', location.origin);
    if (station) target.searchParams.set('station', station);
    return target.href;
  };

  async function loadGoalTeamModule() {
    if (projection) return projection;
    if (!goalTeamModulePromise) {
      const moduleUrl = new URL(assetBase + 'goal_team.js', location.origin);
      if (importAttempt) moduleUrl.searchParams.set('retry', String(importAttempt));
      importAttempt++;
      goalTeamModulePromise = importModule(moduleUrl.href).then(mod => {
        projection = mod;
        return mod;
      }).catch(error => {
        goalTeamModulePromise = null;
        throw error;
      });
    }
    return goalTeamModulePromise;
  }

  async function loadOuterModule() {
    if (outerModuleCache) return outerModuleCache;
    if (!outerModulePromise) {
      const moduleUrl = new URL(assetBase + 'outer.js', location.origin);
      if (outerImportAttempt) moduleUrl.searchParams.set('retry', String(outerImportAttempt));
      outerImportAttempt++;
      outerModulePromise = importModule(moduleUrl.href).then(mod => {
        if (typeof mod?.callHistory !== 'function') throw Error('outer module missing callHistory');
        outerModuleCache = mod;
        return mod;
      }).catch(error => {
        outerModulePromise = null;
        throw error;
      });
    }
    return outerModulePromise;
  }

  const clearStageParams = () => {
    const url = new URL(location.href);
    let changed = false;
    for (const key of ['goal', 'outer_event', 'goal_panel', 'station', 'ledger']) {
      if (url.searchParams.has(key)) { url.searchParams.delete(key); changed = true; }
    }
    if (changed) history.replaceState(history.state, '', url);
  };

  function syncNavState(stageActive, label = '团队工单簿') {
    if (!navLedger) return;
    if (stageActive && !taskView.hidden) {
      navTasks?.classList.remove('active');
      navTasks?.removeAttribute('aria-current');
      navLedger.classList.add('active');
      navLedger.setAttribute('aria-current', 'page');
      if (breadcrumb) breadcrumb.textContent = label;
    } else if (!taskView.hidden) {
      navLedger.classList.remove('active');
      navLedger.removeAttribute('aria-current');
      navTasks?.classList.add('active');
      navTasks?.setAttribute('aria-current', 'page');
      if (breadcrumb) breadcrumb.textContent = '工单工作台';
    } else {
      navLedger.classList.remove('active');
      navLedger.removeAttribute('aria-current');
    }
  }

  function enterStage(label = '团队工单簿') {
    if (!stageRoot) return;
    stageReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    clearOrdinaryFocus?.();
    if (taskView.hidden) navigateView('tasks');
    taskView.dataset.deskMode = 'stage';
    stageRoot.hidden = false;
    syncHomeStream();
    syncNavState(true, label);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  function leaveStage({ fromRoute = false } = {}) {
    cancelPendingNavigation();
    if (!stageRoot) return;
    stageApi?.deactivate?.();
    delete taskView.dataset.deskMode;
    stageRoot.hidden = true;
    syncHomeStream();
    syncNavState(false);
    const returnTarget = stageReturnFocus;
    stageReturnFocus = null;
    if (!fromRoute && returnTarget?.isConnected && !returnTarget.closest('[hidden]')) {
      requestAnimationFrame(() => returnTarget.focus({ preventScroll: true }));
    }
    refresh();
  }

  async function ensureStage() {
    if (!stageRoot || !canaryRequest) return null;
    if (stageApi) return stageApi;
    if (!stagePromise) {
      stagePromise = loadGoalTeamModule().then(teamMod => {
        stageBooting = true;
        try {
          stageApi = teamMod.mountGoalTeam(stageRoot, {
            request: canaryRequest,
            renewSession,
            initial: lastDraftsData || { enabled: true, drafts: [] },
            callHistory: (placeholder, call) => createLazyCallHistory(placeholder, call, loadOuterModule),
            config,
            formalModelInputConsent: true,
            inlineShell: true,
            onReturnHome: ({ fromRoute } = {}) => leaveStage({ fromRoute }),
            onNewTicket: openNewTicket,
            onCloneTicket,
            viewChanged: () => {
              if (!stageBooting && !inStage()) enterStage('团队工单簿');
            },
            onDraftsChange: data => {
              applyDraftsPayload(data);
            },
          });
        } finally {
          stageBooting = false;
        }
        return stageApi;
      }).catch(error => {
        stagePromise = null;
        throw error;
      });
    }
    const api = await stagePromise;
    if (lastDraftsData) api.applyInitialData(lastDraftsData);
    return api;
  }

  async function openTeamTicket(id, anchor = 'progress') {
    const token = ++stageNavToken;
    try {
      const api = await ensureStage();
      if (token !== stageNavToken) return 'cancelled';
      if (!api) return 'failed';
      enterStage('团队工单');
      api.open(id, anchor);
      return 'opened';
    } catch {
      return token !== stageNavToken ? 'cancelled' : 'failed';
    }
  }

  async function openTeamLedger(station = '') {
    const token = ++stageNavToken;
    try {
      const api = await ensureStage();
      if (token !== stageNavToken) return 'cancelled';
      if (!api) return 'failed';
      enterStage('团队工单簿');
      api.openLedger(station);
      return 'opened';
    } catch {
      return token !== stageNavToken ? 'cancelled' : 'failed';
    }
  }

  function buildResultTarget(result) {
    const target = new URL('/workbench', location.origin);
    if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
    else target.searchParams.set('outer_event', result.event_id);
    return target;
  }

  function showDeferredResultLink(result) {
    if (!teamReceipt) return;
    const target = buildResultTarget(result);
    const ref = result.ticket_id || result.event_id || '';
    const link = create('a', '查看上一张已登记工单（' + ref + '）', 'goal-button');
    link.href = target.href;
    teamReceipt.replaceChildren(document.createTextNode('上一张工单已登记，当前视图和草稿已保留。'), link);
  }

  async function openTeamResult(result, { shouldAbort, expectedToken } = {}) {
    if (expectedToken !== undefined && expectedToken !== stageNavToken) {
      showDeferredResultLink(result);
      return 'cancelled';
    }
    const token = ++stageNavToken;
    const isAborted = () => token !== stageNavToken
      || Boolean(document.getElementById('task-dialog')?.open)
      || Boolean(shouldAbort?.());
    try {
      const api = await ensureStage();
      if (isAborted()) { showDeferredResultLink(result); return 'cancelled'; }
      if (!api) return 'failed';
      enterStage('团队工单');
      api.register(result);
      return 'opened';
    } catch {
      if (isAborted()) { showDeferredResultLink(result); return 'cancelled'; }
      location.assign(buildResultTarget(result));
      return 'failed';
    }
  }

  function showList(name) {
    selectedList = name;
    taskView.dataset.deskList = name;
    for (const button of listButtons) button.setAttribute('aria-pressed', String(button.dataset.deskList === name));
    if (ledgerLink) ledgerLink.hidden = name !== 'team';
  }
  for (const button of listButtons) {
    button.addEventListener('click', () => {
      cancelPendingNavigation();
      showList(button.dataset.deskList);
    });
  }

  if (homeSearch) {
    homeSearch.addEventListener('input', () => {
      searchQuery = homeSearch.value.trim().toLowerCase();
      if (lastGroups !== null) renderGroups(lastGroups);
      drawDecisions();
      onSearchChange?.();
    });
  }

  if (ledgerLink) {
    ledgerLink.addEventListener('click', event => {
      if (!isPlainClick(event)) return;
      event.preventDefault();
      openTeamLedger('').then(status => { if (status === 'failed') location.assign(ledgerLink.href); });
    });
  }
  if (approvalLink) {
    approvalLink.addEventListener('click', event => {
      if (!isPlainClick(event)) return;
      event.preventDefault();
      openTeamLedger('decision').then(status => { if (status === 'failed') location.assign(approvalLink.href); });
    });
  }
  for (const { link } of otherLinks) {
    link.addEventListener('click', event => {
      if (!isPlainClick(event)) return;
      event.preventDefault();
      openTeamLedger(link.dataset.station || '').then(status => { if (status === 'failed') location.assign(link.href); });
    });
  }
  if (navLedger) {
    navLedger.addEventListener('click', () => {
      openTeamLedger('').then(status => { if (status === 'failed') location.assign(buildStationFallbackUrl('')); });
    });
  }
  if (navTasks) {
    navTasks.addEventListener('click', () => {
      ++stageNavToken;
      if (inStage()) {
        if (stageApi) stageApi.closeToHome();
        else leaveStage();
      }
    });
  }
  document.addEventListener('click', event => {
    const otherNav = event.target?.closest?.('.nav-item[data-view]');
    if (otherNav && otherNav.dataset.view !== 'tasks') {
      cancelPendingNavigation();
      stageApi?.deactivate?.();
      if (inStage()) {
        delete taskView.dataset.deskMode;
        stageRoot.hidden = true;
        syncNavState(false);
      }
      clearStageParams();
      return;
    }
    if (event.target?.closest?.('[data-wb-select], [data-close-ordinary]')) {
      cancelPendingNavigation();
    }
  });
  if (summaryStrip) {
    summaryStrip.addEventListener('click', event => {
      const pill = event.target?.closest?.('[data-summary-action]');
      if (!pill) return;
      const action = pill.dataset.summaryAction;
      if (action === 'decision') {
        if (ordinaryRows.length + codexRows.length > 0 && !decisions.hidden) {
          decisions.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start' });
          decisionHeading.focus({ preventScroll: true });
        } else {
          openTeamLedger('decision').then(status => { if (status === 'failed') location.assign(buildStationFallbackUrl('decision')); });
        }
      } else {
        openTeamLedger(action).then(status => { if (status === 'failed') location.assign(buildStationFallbackUrl(action)); });
      }
    });
  }

  const approvalView = approvals.closest('.view-panel');
  const stations = [
    ['flight', '正在推进', '当前没有正在推进的团队工单。'],
    ['delivery', '已交付', '交付成果会显示在这里。'],
  ];
  const previewLimit = 4;
  const create = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  const setText = (element, text) => { if (element && element.textContent !== text) element.textContent = text; };
  const read = signal => fetchImpl(draftsEndpoint, { cache: 'no-store', credentials: 'same-origin', signal });
  let homeRead = null, queueKey, decisionKey, sessionPrimed = false;
  let ordinaryRows = [], codexRows = [], codexError = '';

  const matchesSearch = row => !searchQuery || (String(row.title || row.name || '') + ' ' + String(row.id || '')).toLowerCase().includes(searchQuery);

  function card(row, repeatedTitle) {
    const item = create('li', '', 'goal-card');
    const title = create('h4', row.title);
    title.title = row.title;
    const ordinary = Boolean(row.key);
    const ref = ordinary ? row.id.slice(0, 11) : row.id.slice(-8);
    const scope = ordinary ? '普通工单' : row.routerTeam ? '团队工单' : '历史团队工单';
    const isDecision = row.station === 'decision';
    const action = create(ordinary ? 'button' : 'a', isDecision ? row.action : '', isDecision ? 'goal-button' : 'desk-ticket-link');
    if (ordinary) {
      action.type = 'button';
      action.addEventListener('click', () => {
        cancelPendingNavigation();
        openOrdinary(row.id, row.panel, row.anchor);
      });
    } else {
      action.href = '/workbench?' + new URLSearchParams({ goal: row.id, goal_panel: row.anchor });
      action.addEventListener('click', event => {
        if (!isPlainClick(event)) return;
        event.preventDefault();
        openTeamTicket(row.id, row.anchor).then(status => { if (status === 'failed') location.assign(action.href); });
      });
    }
    action.dataset.homeKey = row.key || 'codex:' + row.id;
    action.setAttribute('aria-label', row.action + ' · ' + row.title + ' · ' + scope + ' ' + ref);
    const state = create('span', row.label, 'goal-chip');
    if (isDecision) {
      item.append(state, title);
      if (row.reason && row.reason !== row.label && row.reason !== row.action) item.append(create('p', row.reason, 'goal-muted'));
      if (repeatedTitle) item.append(create('small', scope + ' ' + ref, 'goal-muted'));
    } else {
      action.append(title, state);
      if (repeatedTitle) title.append(create('small', ' · ' + ref, 'desk-short-id'));
      const arrow = create('span', '›', 'desk-row-arrow');
      arrow.setAttribute('aria-hidden', 'true');
      action.append(arrow);
    }
    item.append(action);
    return item;
  }

  function makeCards(rows, visible = rows) {
    const seen = new Set(), repeated = new Set();
    for (const row of rows) {
      if (seen.has(row.title)) repeated.add(row.title);
      seen.add(row.title);
    }
    return visible.map(row => card(row, repeated.has(row.title)));
  }

  function restoreFocus(active, scope, fallback) {
    if (active.isConnected && !active.closest('[hidden]')) return;
    const replacement = Array.from(scope.querySelectorAll('[data-home-key]'))
      .find(action => action.dataset.homeKey === active.dataset.homeKey);
    const folded = replacement?.closest('details:not([open])');
    if (folded) folded.open = true;
    (replacement || fallback).focus({ preventScroll: true });
  }

  function updateSummaryStrip() {
    const enabled = lastGroups !== null;
    if (summaryStrip) summaryStrip.hidden = !enabled;
    if (navLedger) navLedger.hidden = !(enabled || canaryConfirmedEnabled);
    if (!enabled) {
      if (navTeamCount) navTeamCount.hidden = true;
      return;
    }
    const totalDecisions = ordinaryRows.length + codexRows.length;
    const flightCount = lastGroups[0]?.length || 0;
    const deliveryCount = lastGroups[1]?.length || 0;
    const totalTeam = codexRows.length + flightCount + deliveryCount + (lastOtherCounts.dock || 0) + (lastOtherCounts.unknown || 0);
    setText(statDecision, String(totalDecisions));
    setText(statFlight, String(flightCount));
    setText(statDelivery, String(deliveryCount));
    if (navTeamCount) {
      navTeamCount.hidden = false;
      setText(navTeamCount, String(totalTeam));
    }
    const decisionPill = summaryStrip?.querySelector('.is-decision');
    decisionPill?.classList.toggle('has-items', totalDecisions > 0);
  }

  function drawDecisions() {
    const active = document.activeElement;
    const preserve = decisions.contains(active);
    const allRows = [...ordinaryRows, ...codexRows].map(row => ({ ...row, reason: summaryText(row.reason || row.next) }));
    const rows = searchQuery ? allRows.filter(matchesSearch) : allRows;
    const key = JSON.stringify([searchQuery, rows.map(row => [row.key, row.id, row.routerTeam, row.title, row.label, row.reason, row.panel, row.anchor, row.action])]);
    if (key !== decisionKey) {
      decisionKey = key;
      const cards = makeCards(rows);
      decisionList.replaceChildren(...cards.slice(0, 3));
      extraList.replaceChildren(...cards.slice(3));
      extraDecisions.hidden = cards.length <= 3;
      if (extraDecisions.hidden) extraDecisions.open = false;
      setText(extraLabel, '其余 ' + Math.max(0, cards.length - 3) + ' 张待办');
    }
    retry.hidden = !codexError;
    decisionList.hidden = !rows.length;
    decisionCount.hidden = !allRows.length;
    setText(decisionCount, allRows.length + ' 张');
    setText(decisionEmpty, searchQuery && allRows.length ? '当前筛选下没有匹配的待办工单。' : '当前没有需要你决定的工单。');
    decisionEmpty.hidden = Boolean(rows.length || ordinaryStatus.textContent || codexStatus.textContent);
    updateSummaryStrip();
    if (preserve) restoreFocus(active, decisions, decisionHeading);
  }

  function renderGroups(groups) {
    const active = document.activeElement;
    const preserve = content.contains(active) || other.contains(active);
    const filteredGroups = (groups || []).map(rows => searchQuery ? rows.filter(matchesSearch) : rows);
    const key = JSON.stringify([searchQuery, filteredGroups.map(rows => rows.map(row => [row.id, row.routerTeam, row.title, row.anchor, row.label, row.action]))]);
    if (key !== queueKey) {
      queueKey = key;
      content.replaceChildren(...filteredGroups.map((rows, index) => {
        const [station, label, empty] = stations[index];
        const group = create('section', '', 'goal-queue goal-' + station);
        const title = create('h3', label);
        title.id = 'formal-goal-' + station;
        const header = create('div', '', 'goal-queue-title');
        header.append(title);
        if (rows.length) header.append(create('span', rows.length + ' 张', 'goal-count'));
        group.setAttribute('aria-labelledby', title.id);
        group.append(header);
        if (rows.length) {
          const list = create('ul', '', 'goal-home-list');
          list.append(...makeCards(rows, rows.slice(0, previewLimit)));
          group.append(list);
          if (rows.length > previewLimit) {
            const more = create('a', '查看全部 ' + rows.length + ' 张' + label + '工单', 'goal-button');
            more.href = '/workbench?station=' + station;
            more.dataset.homeKey = 'station:' + station;
            more.addEventListener('click', event => {
              if (!isPlainClick(event)) return;
              event.preventDefault();
              openTeamLedger(station).then(status => { if (status === 'failed') location.assign(more.href); });
            });
            group.append(more);
          }
        } else group.append(create('p', searchQuery ? '没有匹配的' + label + '工单。' : empty, 'goal-empty'));
        return group;
      }));
    }
    if (preserve) restoreFocus(active, content, heading);
  }

  function draw(groups, projected = [], otherCounts = {}, message = '') {
    const active = document.activeElement;
    const preserve = content.contains(active) || other.contains(active);
    lastGroups = groups;
    lastOtherCounts = otherCounts;
    if (groups !== null) renderGroups(groups);
    else {
      queueKey = '';
      if (canaryConfirmedEnabled && message) {
        const fallbackNote = create('p', '团队界面脚本暂未加载，仍可直接打开独立团队工单簿处理工单。', 'goal-empty');
        const fallbackLink = create('a', '打开独立团队工单簿', 'goal-button');
        fallbackLink.href = '/workbench';
        content.replaceChildren(fallbackNote, fallbackLink);
      } else {
        content.replaceChildren();
      }
    }
    codexRows = projected;
    codexError = message;
    setText(codexStatus, message);
    setText(approvalStatus, message ? '暂时无法核对待决定的团队工单。连接恢复后会自动更新。' : '');
    const approvalLabel = codexRows.length ? '查看 ' + codexRows.length + ' 张待我决定的团队工单' : '查看待决定的团队工单';
    setText(approvalLink, approvalLabel);
    const hadSearch = Boolean(searchQuery || homeSearch?.value);
    root.hidden = groups === null && !(canaryConfirmedEnabled && Boolean(message));
    listSwitch.hidden = groups === null;
    if (groups !== null) showList(selectedList);
    else {
      delete taskView.dataset.deskList;
      if (hadSearch) {
        searchQuery = '';
        if (homeSearch) homeSearch.value = '';
      }
    }
    approvals.hidden = groups === null && !message;
    for (const { link, label } of otherLinks) {
      const count = otherCounts[link.dataset.station] || 0;
      setText(link, label + ' · ' + count + ' 张');
      link.hidden = !count;
    }
    other.hidden = otherLinks.every(({ link }) => link.hidden);
    drawDecisions();
    if (groups === null && hadSearch) onSearchChange?.();
    if ((root.hidden && (preserve || root.contains(active))) || (approvals.hidden && approvals.contains(active))) {
      document.getElementById('refresh')?.focus({ preventScroll: true });
    }
  }

  function applyDraftsPayload(data) {
    if (!data || data.enabled === false) { canaryConfirmedEnabled = false; lastDraftsData = null; return draw(null); }
    if (data.enabled !== true || !Array.isArray(data.drafts)) return;
    if (!data.drafts.length && data.goal_team_enabled !== true) { canaryConfirmedEnabled = false; lastDraftsData = null; return draw(null); }
    canaryConfirmedEnabled = true;
    lastDraftsData = data;
    if (!projection) return;
    const { projectGoalRow, sortQueue } = projection;
    const rows = data.drafts.filter(row => /^wb-[a-f0-9]{32}$/.test(row?.id))
      .map(row => projectGoalRow(row, { allowFreeText: row.allow_model_input === true }));
    const queue = station => rows.filter(row => row.station === station);
    draw(
      stations.map(([station]) => sortQueue(queue(station), station)),
      sortQueue(queue('decision'), 'decision'),
      { dock: queue('dock').length, unknown: queue('unknown').length },
    );
  }

  async function refresh() {
    if (homeRead || !homeVisible()) return;
    const controller = new AbortController();
    const current = () => homeRead === controller && homeVisible();
    homeRead = controller;
    homeStreamPending = false;
    retry.setAttribute('aria-disabled', 'true');
    try {
      if (!sessionPrimed) {
        await renewSession();
        if (!current()) return;
        sessionPrimed = true;
      }
      let response = await read(controller.signal);
      if (!current()) return;
      if (response.status === 403) {
        await renewSession();
        if (!current()) return;
        response = await read(controller.signal);
        if (!current()) return;
      }
      if (response.status === 404) { homeRefreshHealthy = true; canaryConfirmedEnabled = false; lastDraftsData = null; return draw(null); }
      if (!response.ok) throw Error('无法读取团队工单');
      const data = await response.json();
      if (!current()) return;
      if (data.enabled === false) { homeRefreshHealthy = true; canaryConfirmedEnabled = false; lastDraftsData = null; return draw(null); }
      if (data.enabled !== true || !Array.isArray(data.drafts)) throw Error('团队工单记录不可用');
      if (!data.drafts.length && data.goal_team_enabled !== true) { homeRefreshHealthy = true; canaryConfirmedEnabled = false; lastDraftsData = null; return draw(null); }
      canaryConfirmedEnabled = true;
      if (!projection) {
        await loadGoalTeamModule();
      }
      if (current()) {
        homeRefreshHealthy = true;
        applyDraftsPayload(data);
      }
    } catch {
      if (current()) {
        homeRefreshHealthy = false;
        draw(null, [], {}, '团队工单待办暂无法核对。连接恢复后会自动更新，也可以重试。');
      }
    } finally {
      if (homeRead === controller) {
        retry.removeAttribute('aria-disabled');
        homeRead = null;
        if (homeStreamPending) refresh();
      }
    }
  }

  const observer = new MutationObserver(() => {
    if (taskView.hidden) {
      cancelPendingNavigation();
      stageApi?.deactivate?.();
      if (inStage()) {
        delete taskView.dataset.deskMode;
        stageRoot.hidden = true;
        syncNavState(false);
      }
    }
    syncHomeStream();
    refresh();
  });
  for (const view of [taskView, approvalView]) observer.observe(view, { attributeFilter: ['hidden'] });
  const handleHash = () => {
    if (location.hash && location.hash !== '#tasks' && !TICKET_ANCHOR_HASHES.has(location.hash.slice(1))) {
      cancelPendingNavigation();
      stageApi?.deactivate?.();
    }
    syncHomeStream();
  };
  window.addEventListener('hashchange', handleHash);
  retry.addEventListener('click', refresh);
  const pageRefresh = document.getElementById('refresh');
  const handleRefresh = () => {
    if (inStage()) stageApi?.refresh();
    else refresh();
  };
  pageRefresh?.addEventListener('click', handleRefresh);
  let homeStream = null;
  let homeStreamActive = false;
  let homeStreamReady = false, homeStreamKey = '', homeStreamPending = false, homeRefreshHealthy = false, pageSuspended = false;
  function homeVisible() {
    return root.isConnected !== false && !document.hidden && !pageSuspended &&
      !(taskView.hidden && approvalView.hidden) && !inStage();
  }
  function syncHomeStream() {
    if (homeVisible()) {
      if (homeStreamActive) return;
      homeStreamActive = true;
      homeStream.start('');
    } else {
      homeRead?.abort();
      homeRead = null;
      retry.removeAttribute('aria-disabled');
      if (!homeStreamActive) return;
      homeStream.stop();
      homeStreamActive = false;
      homeStreamReady = false;
      homeStreamKey = '';
      homeStreamPending = false;
    }
  }
  homeStream = createOuterStreamClient({
    baseEndpoint: config.streamEndpoint || '/api/outer-canary/stream',
    onSnapshot: data => {
      if (!homeStreamActive || !homeVisible() || data?.enabled !== true || !Array.isArray(data.drafts)) return;
      const key = outerSnapshotKey(data);
      if (homeStreamReady && key === homeStreamKey) return;
      homeStreamReady = true;
      homeStreamKey = key;
      homeStreamPending = true;
      refresh();
    },
    onStateChange: ({ connected }) => {
      if (!connected) homeStreamReady = false;
    },
  });
  const handleOnline = () => { syncHomeStream(); refresh(); };
  const handlePageShow = () => { pageSuspended = false; handleOnline(); };
  const handlePageHide = () => { pageSuspended = true; syncHomeStream(); };
  document.addEventListener('visibilitychange', handleOnline);
  window.addEventListener('pageshow', handlePageShow);
  window.addEventListener('pagehide', handlePageHide);
  window.addEventListener('online', handleOnline);
  const timer = setInterval(() => {
    syncHomeStream();
    if (root.isConnected === false) {
      clearInterval(timer);
      observer.disconnect?.();
      document.removeEventListener?.('visibilitychange', handleOnline);
      window.removeEventListener?.('pageshow', handlePageShow);
      window.removeEventListener?.('pagehide', handlePageHide);
      window.removeEventListener?.('online', handleOnline);
      window.removeEventListener?.('hashchange', handleHash);
      pageRefresh?.removeEventListener?.('click', handleRefresh);
    } else if (!homeStreamReady || !homeRefreshHealthy || homeStreamPending) refresh();
  }, 10000);
  syncHomeStream();
  document.querySelector('.nav-item[data-view="tasks"] .nav-count')?.setAttribute('hidden', '');
  decisions.hidden = false;

  function buildWorkbenchFallbackUrl(query) {
    const target = new URL('/workbench', location.origin);
    for (const key of ['goal', 'outer_event', 'goal_panel', 'station']) {
      if (query.has(key)) target.searchParams.set(key, query.get(key));
    }
    if (location.hash && location.hash !== '#tasks') target.hash = location.hash;
    return target.href;
  }

  // 支持直达链接（/?goal=...、/?outer_event=...、/?station=...、/?ledger=1）在同页展开；内嵌模块加载失败时回退独立 /workbench 保留目标编号与锚点。
  function initRoute() {
    const initialQuery = new URLSearchParams(location.search);
    const onTasksHash = !location.hash || location.hash === '#tasks';
    const isDirectTicket = initialQuery.has('goal') || initialQuery.has('outer_event');
    const onTicketAnchorHash = isDirectTicket && TICKET_ANCHOR_HASHES.has(location.hash.slice(1));
    const isDirectLedger = initialQuery.has('station') || initialQuery.get('ledger') === '1';
    if (isDirectTicket && (onTasksHash || onTicketAnchorHash)) {
      const token = ++stageNavToken;
      const fallbackUrl = buildWorkbenchFallbackUrl(initialQuery);
      enterStage('团队工单');
      ensureStage().then(api => {
        if (token !== stageNavToken) return;
        if (!api) location.assign(fallbackUrl);
      }).catch(() => {
        if (token === stageNavToken) location.assign(fallbackUrl);
      });
    } else if (onTasksHash && isDirectLedger) {
      const token = ++stageNavToken;
      const fallbackUrl = buildWorkbenchFallbackUrl(initialQuery);
      enterStage('团队工单簿');
      ensureStage().then(api => {
        if (token !== stageNavToken) return;
        if (!api) location.assign(fallbackUrl);
      }).catch(() => {
        if (token === stageNavToken) location.assign(fallbackUrl);
      });
    } else {
      refresh();
    }
  }

  return {
    initRoute,
    setOrdinary(rows) {
      ordinaryRows = rows || [];
      setText(ordinaryStatus, rows ? '' : '普通工单待办暂无法核对。连接恢复后会自动更新。');
      drawDecisions();
    },
    filterOrdinary(tasks) {
      return searchQuery ? tasks.filter(matchesSearch) : tasks;
    },
    hasSearch() {
      return Boolean(searchQuery);
    },
    openTeamTicket,
    openTeamLedger,
    openTeamResult,
    navToken: () => stageNavToken,
    notifyDeferredResult: showDeferredResultLink,
    cancelPendingNavigation,
    closeStage() {
      cancelPendingNavigation();
      if (!inStage()) return;
      if (stageApi) stageApi.closeToHome();
      else leaveStage();
    },
  };
}
