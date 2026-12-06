// 团队工单簿与工单详情主控制器：由显式 ENTRY_CONFIG 驱动接口前缀与能力开关，供独立工作台与正式同壳工作台共用。

import { ENTRY_CONFIG } from './entry_config.js';
import { outerCommandUrl } from './config.js';
import { button, copy, details, el, position, restorePosition, time } from './dom_helpers.js';
import { draftPreviewKey, draftStore, stagedPreferenceKey } from './draft_preview.js';
import { createOuterStreamClient, outerSnapshotKey } from './sse_client.js';
import { teamRecipient, teamUsesAntigravity, teamUsesCodex } from './team_defaults.js';
import { extractCloneConfig } from './ticket_templates.js';
import {
  anchors,
  canContinue,
  canExtendBudget,
  canRequestPlan,
  canReviseAtDecision,
  currentClarification,
  formalQueueLabels,
  needsModelConsent,
  pendingTicketSelection,
  preferenceOf,
  projectGoalRow,
  queues,
  sortQueue,
  tabs,
  workflowSteps,
} from './ticket_projection.js';
import { createTicketSectionRenderers } from './ticket_sections.js';

export function mountGoalTeam(root, {
  request,
  renewSession,
  initial,
  regularOpen,
  regularVisibility,
  viewChanged,
  callHistory,
  config = ENTRY_CONFIG,
  formalModelInputConsent = config.formalModelInputConsent,
  inlineShell = false,
  onReturnHome = null,
  onNewTicket = null,
  onCloneTicket = null,
  onDraftsChange = null,
} = {}) {
  const effectiveConfig = config || ENTRY_CONFIG;
  const call = (command, data) => request(outerCommandUrl(effectiveConfig, command), data);
  const supportsExperiments = !formalModelInputConsent;
  const requiresModelConsent = row => formalModelInputConsent || Boolean(row.ticket_team);
  const canSendText = row => !requiresModelConsent(row) || row.allow_model_input === true;
  const project = row => projectGoalRow(row, { allowFreeText: canSendText(row) });
  const getDraft = draftStore();

  const queueHead = el('div', null, 'goal-toolbar');
  const filterBar = el('div', null, 'goal-actions');
  const search = el('input');
  search.type = 'search';
  search.placeholder = '搜索标题或工单号';
  search.setAttribute('aria-label', '搜索标题或工单号');
  const connection = el('p', '正在读取工单', 'goal-connection');
  connection.setAttribute('role', 'status');
  const queueBox = el('div', null, 'goal-queues');
  const main = el('article', null, 'goal-ticket');
  const notice = el('p', '', 'goal-feedback');
  notice.setAttribute('role', 'status');
  const sidebar = el('div', null, 'goal-sidebar');
  const confirmBox = el('dialog', null, 'goal-confirm');
  confirmBox.setAttribute('aria-labelledby', 'goal-confirm-title');

  let data = initial, regular = [], regularFresh = true, focused = '', eventId = '', activeRegular = '';
  let filter = '', panel = 'progress', section = '', selectedSnapshot, connected = Boolean(initial), checkedAt = '', commandInFlight = false;
  let loadVersion = 0, listKey = '', detailKey = '', focusNext = false, returnFocus = '', confirmation = null;
  let openDirection = null, sessionExpired = false, activeRefreshVersion = 0, refreshAbort = null;
  const REFRESH_TIMEOUT_MS = 30000;
  let streamClient = null;
  let streamActive = false;
  let streamReady = false, streamKey = '', streamRefreshPending = false, pageSuspended = false;

  function stopStream() {
    if (streamActive) streamClient?.stop();
    streamActive = false;
    streamReady = false;
    streamKey = '';
    streamRefreshPending = false;
  }

  function drainStreamRefresh() {
    if (streamRefreshPending && !document.hidden && streamActive) refresh({ background: true });
  }

  function syncStreamTarget() {
    if (!streamClient) return;
    const hidden = Boolean(root.closest('[hidden]')) || document.hidden || pageSuspended;
    if (hidden || !root.isConnected) {
      stopStream();
      return;
    }
    if (!streamActive) {
      streamClient.start(focused);
      streamActive = true;
    } else if (streamClient.getTicketId() !== focused) {
      streamReady = false;
      streamKey = '';
      streamRefreshPending = false;
      streamClient.setTicket(focused);
    }
  }

  function cancelActiveRefresh() {
    if (refreshAbort) {
      refreshAbort();
      refreshAbort = null;
    }
    activeRefreshVersion = 0;
  }
  function resetConfirm() {
    confirmation = null;
    if (confirmBox.open) confirmBox.close();
  }
  function raceWithCancelAndTimeout(promise, pass) {
    let timer = null;
    let settled = false;
    return new Promise((resolve, reject) => {
      const finish = (fn, value) => {
        if (settled) return;
        settled = true;
        if (timer !== null) { clearTimeout(timer); timer = null; }
        fn(value);
      };
      refreshAbort = () => {
        finish(reject, Object.assign(Error('请求已取消'), { aborted: true }));
      };
      if (typeof setTimeout === 'function') {
        timer = setTimeout(() => {
          finish(reject, Error('请求超时，等待下次自动重试'));
        }, REFRESH_TIMEOUT_MS);
        timer?.unref?.();
      }
      Promise.resolve(promise).then(
        val => finish(resolve, val),
        err => finish(reject, err),
      );
      if (pass !== loadVersion) finish(reject, Object.assign(Error('请求已失效'), { aborted: true }));
    });
  }

  const rejectedDrafts = new Map();
  const tokens = new Map();
  const known = new Set((initial?.drafts || []).map(row => row.id));
  const cache = new Map();

  const confirmTitle = el('h3');
  confirmTitle.id = 'goal-confirm-title';
  const confirmText = el('p');
  confirmText.id = 'goal-confirm-text';
  confirmBox.setAttribute('aria-describedby', confirmText.id);
  const confirmActions = el('div', null, 'goal-actions');
  const cancelButton = button('取消', () => confirmBox.close());
  const confirmButton = button('确认', () => {
    const action = confirmation;
    confirmBox.close();
    action?.();
  }, 'primary');
  confirmActions.append(cancelButton, confirmButton);
  confirmBox.append(confirmTitle, confirmText, confirmActions);
  confirmBox.addEventListener('close', () => {
    if (!confirmBox.open) confirmation = null;
    queueMicrotask(drainStreamRefresh);
  });

  function approveAction(heading, text, label, fn, cancelLabel = '取消') {
    confirmTitle.textContent = heading;
    confirmText.textContent = text;
    confirmButton.textContent = label;
    cancelButton.textContent = cancelLabel;
    cancelActiveRefresh();
    ++loadVersion;
    confirmation = fn;
    confirmBox.showModal();
    cancelButton.focus();
  }

  function askModelInputConsent(row, purpose, label, submit, consequence = '') {
    const profile = row.approval_terms?.execution_profile || row.mandate?.execution_profile || null;
    const selections = profile?.selections || null;
    const pureAgy = Boolean(
      profile?.version >= 7 && row.allow_antigravity_input === true && selections && !teamUsesCodex(selections)
    );
    const google = row.allow_antigravity_input === true || (selections ? teamUsesAntigravity(selections) : false);
    const recipientInput = pureAgy ? selections : google;
    const payload = pureAgy
      ? { allow_antigravity_input: true }
      : { allow_model_input: true, ...(google ? { allow_antigravity_input: true } : {}) };
    approveAction(
      '允许发送本次内容给 ' + teamRecipient(recipientInput) + '？',
      [purpose, consequence].filter(Boolean).join('\n'),
      label,
      () => submit(payload),
    );
  }

  function route() {
    const query = new URLSearchParams(location.search);
    const hash = location.hash.slice(1);
    return {
      id: query.get('goal') || '',
      regular: query.get('task') || '',
      event: query.get('outer_event') || '',
      filter: query.get('station') || '',
      ledger: query.get('ledger') === '1',
      section: query.get('goal_panel') || (Object.hasOwn(anchors, hash) ? hash : ''),
    };
  }

  function writeRoute({ id = '', event = '', anchor = '', regularId = '', ledger = false, clearLedger = false, replace = false } = {}) {
    const url = new URL(location.href);
    for (const key of ['goal', 'outer_event', 'goal_panel', 'task', 'new', 'station', 'ledger', 'panel', 'mode', 'round', 'node', 'source', 'revision', 'native', 'ci', 'cite']) {
      url.searchParams.delete(key);
    }
    if (id) url.searchParams.set('goal', id);
    if (event) url.searchParams.set('outer_event', event);
    if (anchor) url.searchParams.set('goal_panel', anchor);
    if (regularId) url.searchParams.set('task', regularId);
    if (!clearLedger) {
      if (formalModelInputConsent && filter) url.searchParams.set('station', filter);
      if (inlineShell && ledger && !id && !event && !regularId) url.searchParams.set('ledger', '1');
    }
    url.hash = 'tasks';
    history[replace ? 'replaceState' : 'pushState'](history.state, '', url);
  }

  function syncFilter() {
    for (const btn of filterBar.children) {
      btn.setAttribute('aria-pressed', String(btn.dataset.filter === filter));
    }
  }

  function showFilters() {
    const options = formalModelInputConsent
      ? [['', '全部工单'], ...Object.entries(queues).map(([key, [label]]) => [key, formalQueueLabels[key] || label])]
      : [['', '工作台'], ['all', '全部工单'], ['decision', '待我处理'], ['dock', '已暂停与停止'], ['unknown', '待核对']];
    for (const [key, label] of options) {
      const btn = button(label, () => {
        filter = key;
        syncFilter();
        drawList();
        if (formalModelInputConsent) writeRoute({ id: focused, event: eventId, anchor: focused ? section : '', regularId: activeRegular, ledger: inlineShell && !focused && !eventId, replace: true });
      });
      btn.dataset.filter = key;
      filterBar.append(btn);
    }
  }

  function syncRoute({ fromPopstate = false } = {}) {
    const from = route();
    resetConfirm();
    cancelActiveRefresh();
    ++loadVersion;
    eventId = from.event;
    focused = from.id || (known.has(from.regular) ? from.regular : '');
    activeRegular = focused ? '' : from.regular;
    section = from.section || 'progress';
    panel = anchors[section] || 'progress';
    filter = Object.hasOwn(queues, from.filter) ? from.filter : '';
    focusNext = Boolean(focused && from.section);
    syncFilter();
    regularVisibility?.(Boolean(activeRegular));
    if (inlineShell) {
      const onTasksHash = !location.hash || location.hash === '#tasks';
      const onTicketAnchorHash = Boolean((focused || eventId) && Object.hasOwn(anchors, location.hash.slice(1)));
      if (!onTasksHash && !onTicketAnchorHash) {
        stopStream();
        drawList();
        drawDetail();
        return;
      }
      const stageActive = Boolean(focused || eventId || filter || from.ledger);
      if (!stageActive) {
        stopStream();
        drawList();
        drawDetail();
        if (fromPopstate) onReturnHome?.({ fromRoute: true });
        return;
      }
      if (fromPopstate) viewChanged?.();
    }
    drawList();
    drawDetail(cache.get(focused));
    syncStreamTarget();
    refresh();
  }

  function open(id, anchor, isRegular = false) {
    returnFocus = (isRegular ? 'goal-regular-' : 'goal-open-') + id;
    resetConfirm();
    cancelActiveRefresh();
    ++loadVersion;
    focused = isRegular ? '' : id;
    activeRegular = isRegular ? id : '';
    eventId = '';
    section = anchor || 'progress';
    panel = anchors[section] || 'progress';
    focusNext = !isRegular;
    writeRoute(isRegular ? { regularId: id } : { id, anchor: section });
    regularVisibility?.(isRegular);
    viewChanged?.();
    if (isRegular) regularOpen?.(id, anchor);
    drawList();
    drawDetail(cache.get(focused));
    syncStreamTarget();
    refresh();
  }

  function back() {
    const previous = returnFocus || (focused ? 'goal-open-' + focused : 'goal-regular-' + activeRegular);
    resetConfirm();
    cancelActiveRefresh();
    ++loadVersion;
    focused = '';
    eventId = '';
    activeRegular = '';
    selectedSnapshot = undefined;
    focusNext = false;
    writeRoute({ ledger: inlineShell });
    regularVisibility?.(false);
    drawList();
    drawDetail();
    syncStreamTarget();
    requestAnimationFrame(() => document.getElementById(previous)?.focus());
  }

  function deactivate() {
    resetConfirm();
    cancelActiveRefresh();
    ++loadVersion;
    focused = '';
    eventId = '';
    activeRegular = '';
    selectedSnapshot = undefined;
    detailKey = '';
    openDirection = null;
    focusNext = false;
    regularVisibility?.(false);
    stopStream();
    main.replaceChildren();
  }

  function closeToHome() {
    deactivate();
    filter = '';
    syncFilter();
    writeRoute({ clearLedger: true });
    drawList();
    drawDetail();
    onReturnHome?.({ fromRoute: false });
  }

  function openLedger(stationFilter = '') {
    resetConfirm();
    cancelActiveRefresh();
    ++loadVersion;
    focused = '';
    eventId = '';
    activeRegular = '';
    selectedSnapshot = undefined;
    focusNext = false;
    filter = Object.hasOwn(queues, stationFilter) ? stationFilter : '';
    syncFilter();
    writeRoute({ ledger: true });
    regularVisibility?.(false);
    viewChanged?.();
    drawList();
    drawDetail();
    syncStreamTarget();
    refresh();
    requestAnimationFrame(() => search.focus({ preventScroll: true }));
  }

  function drawList() {
    if (data) for (const row of data.drafts || []) known.add(row.id);
    const goalRows = (data?.drafts || []).map(project);
    const rows = [...goalRows, ...regular.filter(row => !known.has(row.id))];
    const match = search.value.trim().toLowerCase();
    const shown = rows.filter(row => (!match || (row.title + ' ' + row.id).toLowerCase().includes(match)) &&
      (!filter || filter === 'all' || row.station === filter));
    const counts = new Map();
    for (const row of shown) counts.set(row.title, (counts.get(row.title) || 0) + 1);
    const layout = filter && filter !== 'all' ? [filter] :
      formalModelInputConsent || filter === 'all' ? Object.keys(queues) : ['decision', 'flight', 'delivery'];
    const unconfirmed = !connected || !regularFresh;
    const key = JSON.stringify([focused, activeRegular, shown, layout, connected, regularFresh, unconfirmed && checkedAt, Boolean(data)]);
    if (key === listKey) return;
    listKey = key;
    const saved = position(queueBox);
    queueBox.replaceChildren();
    connection.textContent = !data ? '正在读取工单' : unconfirmed
      ? '连接中断 · 上次更新 ' + (checkedAt || '待核对') : '';
    if (formalModelInputConsent && !filter && !shown.length) {
      const message = !data || unconfirmed ? '正在核对工单列表。' : match ? '没有匹配的工单。' : '目前还没有团队工单。';
      queueBox.append(el('p', message, 'goal-empty'));
    }
    for (const station of layout) {
      const [label, empty] = queues[station];
      const queue = el('section', null, 'goal-queue goal-' + station);
      queue.setAttribute('aria-labelledby', 'goal-queue-' + station);
      const head = el('div', null, 'goal-queue-title');
      const heading = el('h2', (formalModelInputConsent && formalQueueLabels[station]) || label);
      heading.id = 'goal-queue-' + station;
      const group = sortQueue(shown.filter(row => row.station === station), station);
      if (formalModelInputConsent && !filter && !group.length) continue;
      const count = el('span', unconfirmed ? '—' : String(group.length), 'goal-count');
      head.append(heading, count);
      queue.append(head);
      if (!group.length) queue.append(el('p', unconfirmed ? '暂未取得队列状态。' : empty, 'goal-empty'));
      for (const card of group) {
        const tile = el('article', null, 'goal-card');
        const selected = (card.regular ? activeRegular : focused) === card.id;
        if (selected) tile.classList.add('is-selected');
        const go = button(card.action, () => open(card.id, card.anchor, card.regular), station === 'decision' ? 'primary' : '');
        go.id = (card.regular ? 'goal-regular-' : 'goal-open-') + card.id;
        go.setAttribute('aria-label', card.action + ' · ' + card.title);
        if (selected) go.setAttribute('aria-current', 'true');
        if (formalModelInputConsent) {
          const tileHeading = el('h3');
          go.textContent = card.title;
          go.className = 'goal-ledger-open';
          go.title = card.title;
          tileHeading.append(go);
          const info = el('div', null, 'goal-ledger-info');
          info.append(tileHeading);
          if (counts.get(card.title) > 1) info.append(el('small', card.id.slice(-8), 'goal-muted'));
          if (station === 'decision' && card.reason) info.append(el('p', card.reason, 'goal-ledger-description'));
          const action = el('span', card.action, 'goal-ledger-action');
          action.setAttribute('aria-hidden', 'true');
          tile.append(info, el('span', card.label, 'goal-chip'), action);
          queue.append(tile);
          continue;
        }
        tile.append(el('span', card.label, 'goal-chip'), el('h3', card.title));
        if (counts.get(card.title) > 1) tile.append(el('small', card.id.slice(-8), 'goal-muted'));
        if (station === 'decision' && card.reason && card.next && card.next !== card.reason) {
          const explanation = el('dl', null, 'goal-why');
          explanation.append(el('dt', '为什么等你'), el('dd', card.reason), el('dt', '你要做什么'), el('dd', card.next));
          tile.append(explanation);
        } else {
          if (card.reason) tile.append(el('p', card.reason, 'goal-muted'));
          if (card.next && card.next !== card.reason) tile.append(el('p', card.next));
        }
        if (card.at && station === 'delivery') tile.append(el('small', time(card.at), 'goal-muted'));
        tile.append(go);
        queue.append(tile);
      }
      queueBox.append(queue);
    }
    restorePosition(queueBox, saved);
  }

  function binding(row) {
    return { ticket_id: row.id, revision: row.revision, goal_revision: row.goal_revision, acceptance_revision: row.acceptance_revision };
  }

  async function perform(row, command, fields, feedback, success, draft, nextAnchor) {
    if (commandInFlight || !connected || row.id !== focused || selectedSnapshot !== row) return false;
    const useTicketRevision = ['pause', 'resume', 'stop', 'extend_team_budget', 'lock_blind_ballot', 'authorize_model_input'].includes(command) ||
      (requiresModelConsent(row) && command === 'submit');
    const version = useTicketRevision ? { ticket_id: row.id, revision: row.revision } : binding(row);
    const payload = { ...version, ...fields };
    const fingerprint = JSON.stringify([command, payload]);
    let requestId = tokens.get(fingerprint) || draft?.data.requests?.[fingerprint];
    if (!requestId) requestId = crypto.randomUUID();
    tokens.set(fingerprint, requestId);
    const submitDraftVersion = draft?.version?.() ?? 0;
    draft?.save({ requests: { ...draft.data.requests, [fingerprint]: requestId } });
    commandInFlight = true;
    cancelActiveRefresh();
    const actionVersion = ++loadVersion;
    let accepted = false;
    root.querySelectorAll('[data-goal-write]').forEach(node => { node.disabled = true; });
    feedback.textContent = '正在提交…';
    try {
      const result = await call(command, { ...payload, request_id: requestId });
      accepted = true;
      tokens.delete(fingerprint);
      if (draft?.clearIfVersion) draft.clearIfVersion(submitDraftVersion, fingerprint);
      else draft?.clear();
      if (actionVersion === loadVersion && row.id === focused && !root.closest('[hidden]')) {
        if (result.event_id && command === 'submit') {
          eventId = result.event_id;
          writeRoute({ id: row.id, event: eventId, anchor: section, replace: true });
        }
        if (nextAnchor) {
          section = nextAnchor;
          panel = anchors[section];
          focusNext = true;
          writeRoute({ id: row.id, anchor: section, replace: true });
        }
        notice.textContent = success;
        feedback.textContent = success;
      }
    } catch (error) {
      if (actionVersion === loadVersion && !root.closest('[hidden]')) {
        notice.textContent = command === 'stop' ? '取消未完成。' + error.message :
          error.message + '。已保留填写内容，正在核对原单状态。';
        feedback.textContent = notice.textContent;
      }
    } finally {
      commandInFlight = false;
      root.querySelectorAll('[data-goal-write]').forEach(node => { node.disabled = !connected || node.dataset.requiresSelection === 'true'; });
      await refresh();
    }
    return accepted;
  }

  function writeButton(label, id, fn, primary = false) {
    const node = button(label, fn, primary ? 'primary' : '');
    node.id = id;
    node.dataset.goalWrite = '';
    node.disabled = !connected || commandInFlight;
    return node;
  }

  function actionStatus(parent) {
    const status = el('p', '', 'goal-feedback');
    status.setAttribute('role', 'status');
    parent.append(status);
    return status;
  }

  function invalidateDirection(direction, q, status) {
    if (!direction || direction !== openDirection || direction.row.id !== focused) return;
    rejectedDrafts.set(draftPreviewKey(direction.row, q), status);
    ++loadVersion;
    if (status === 403) {
      sessionExpired = true;
      connected = false;
      drawList();
    }
    drawDetail(direction.row);
    refresh();
  }

  const sections = createTicketSectionRenderers({
    config: effectiveConfig,
    request,
    call,
    callHistory,
    formalModelInputConsent,
    supportsExperiments,
    requiresModelConsent,
    canSendText,
    getDraft,
    getConnected: () => connected,
    getCommandInFlight: () => commandInFlight,
    getFocused: () => focused,
    isCurrentBoardView: row => row === selectedSnapshot && row.id === focused && connected &&
      !commandInFlight && !confirmBox.open && !pageSuspended && !document.hidden && !root.closest('[hidden]'),
    getSection: () => section,
    getStreamConnected: () => streamReady && Boolean(streamClient?.isConnected()),
    actionStatus,
    writeButton,
    approveAction,
    askModelInputConsent,
    perform,
    invalidateDirection,
  });

  function tabNav(row) {
    const nav = el('nav', null, 'goal-tabs');
    nav.setAttribute('aria-label', '工单内容分区');
    for (const [name, label] of Object.entries(tabs)) {
      const tab = button(label, () => {
        ++loadVersion;
        panel = name;
        section = name;
        writeRoute({ id: row.id, anchor: name });
        drawDetail(row);
        document.getElementById('goal-tab-' + name)?.focus({ preventScroll: true });
      });
      tab.id = 'goal-tab-' + name;
      if (name === panel) tab.setAttribute('aria-current', 'page');
      nav.append(tab);
    }
    return nav;
  }

  function focusSection() {
    if (!focusNext) return;
    focusNext = false;
    requestAnimationFrame(() => {
      const explicitTarget = section !== 'progress' && section !== 'artifacts' && section !== 'decisions'
        ? document.getElementById('goal-section-' + section)
        : null;
      const target = explicitTarget || document.getElementById('goal-ticket-title');
      if (!target) return;
      for (let parent = target; parent && parent !== main; parent = parent.parentElement) {
        if (parent instanceof HTMLDetailsElement) parent.open = true;
      }
      target.tabIndex = -1;
      if (explicitTarget) {
        target.scrollIntoView({ block: 'nearest' });
      } else if (inlineShell && typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
        window.scrollTo({ top: 0, behavior: 'instant' });
      } else {
        (document.getElementById('goal-back') || target).scrollIntoView?.({ block: 'nearest' });
      }
      target.focus({ preventScroll: true });
    });
  }

  function detailNavigation() {
    const nav = el('nav', null, 'goal-nav-links');
    nav.setAttribute('aria-label', '工单返回入口');
    const backButton = button(formalModelInputConsent ? '← 返回团队工单簿' : '← 返回工单', back, 'quiet');
    backButton.id = 'goal-back';
    nav.append(backButton);
    if (formalModelInputConsent) {
      const home = el('a', '返回工单工作台', 'goal-button quiet');
      home.id = 'goal-home-return';
      home.href = '/#tasks';
      if (inlineShell && onReturnHome) {
        home.addEventListener('click', event => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
          event.preventDefault();
          closeToHome();
        });
      }
      nav.append(home);
    }
    return nav;
  }

  function drawDetail(row, receipt) {
    root.classList.toggle('has-ticket', Boolean(focused || eventId));
    if (activeRegular) {
      const key = 'regular/' + activeRegular;
      if (detailKey !== key) {
        detailKey = key;
        openDirection = null;
        main.replaceChildren(detailNavigation());
      }
      main.hidden = false;
      return;
    }
    main.hidden = !focused && !eventId;
    if (main.hidden) { detailKey = ''; openDirection = null; main.replaceChildren(); return; }
    const pref = row && preferenceOf(row);
    const rejected = row && rejectedDrafts.get(draftPreviewKey(row, pref));
    const key = outerSnapshotKey([focused, eventId, row, receipt, panel, section, connected, streamReady, rejected]);
    if (key === detailKey) { focusSection(); return; }
    const saved = position(main);
    selectedSnapshot = row;
    detailKey = key;
    const navigation = detailNavigation();
    if (!row) {
      openDirection = null;
      main.replaceChildren(navigation);
      const selecting = pendingTicketSelection(receipt);
      main.append(el('h2', selecting ? '这条需求属于哪张工单？' : eventId ? '需求已收到，正在建立工单' : '正在核对原单'));
      if (eventId) main.append(el('p', '收件号 ' + eventId, 'goal-muted'));
      if (selecting && !supportsExperiments && !receipt.router_selection) {
        main.append(el('p', '请从工单簿打开已有工单，再提交补充要求。', 'goal-muted'));
      } else if (selecting) {
        const choices = el('div', null, 'goal-actions');
        for (const item of [...(receipt.choices || []), { id: null, summary: '新建工单' }]) {
          const choice = button(item.summary || item.id, async () => {
            if (commandInFlight || !connected) return;
            const originVersion = loadVersion;
            const original = eventId, fingerprint = JSON.stringify(['select', original, item.id]);
            commandInFlight = true;
            choice.disabled = true;
            const request_id = tokens.get(fingerprint) || crypto.randomUUID();
            tokens.set(fingerprint, request_id);
            try {
              const result = await call('select', { event_id: original, ticket_id: item.id, request_id });
              tokens.delete(fingerprint);
              if (originVersion === loadVersion && !root.closest('[hidden]') && eventId === original) {
                focused = result.ticket_id || '';
                eventId = result.event_id || '';
                focusNext = true;
                writeRoute({ id: focused, event: eventId, replace: true });
              }
            } catch (error) {
              if (originVersion === loadVersion && !root.closest('[hidden]')) notice.textContent = error.message;
            } finally {
              commandInFlight = false;
              choice.disabled = false;
              if (originVersion === loadVersion && !root.closest('[hidden]')) await refresh();
            }
          });
          choices.append(choice);
        }
        main.append(choices);
      }
      return;
    }
    const model = project(row), header = el('header', null, 'goal-detail-head'), view = row.journey || {};
    main.dataset.station = model.station;
    const heading = el(formalModelInputConsent && !inlineShell ? 'h1' : 'h2', model.title);
    heading.id = 'goal-ticket-title';
    heading.tabIndex = -1;
    const identity = el('div', null, 'goal-actions');
    identity.append(el('span', model.label, 'goal-chip'), el('small', time(model.at), 'goal-muted'));
    const copyId = button('工单 ' + row.id.slice(-8), async () => {
      try { await navigator.clipboard.writeText(row.id); notice.textContent = '工单号已复制。'; }
      catch { notice.textContent = row.id; }
    }, 'quiet');
    copyId.id = 'goal-copy-id';
    copyId.title = row.id;
    identity.append(copyId);
    if (onCloneTicket) {
      const cloneBtn = button('按同配置再来一单', () => {
        const cfg = extractCloneConfig(row);
        if (cfg) onCloneTicket(cfg);
      }, 'quiet');
      cloneBtn.id = 'goal-clone-ticket';
      identity.append(cloneBtn);
    }
    header.append(heading, identity);
    if (canContinue(row) && canSendText(row)) {
      const resume = button('继续修改或追问', () => {
        ++loadVersion;
        panel = 'artifacts';
        section = 'continue';
        focusNext = true;
        writeRoute({ id: row.id, anchor: section });
        drawDetail(row);
      });
      resume.id = 'goal-open-continuation';
      identity.append(resume);
    } else if (row.ticket_team && row.status !== 'STOPPED' && canSendText(row)) {
      identity.append(button('补充到原单', () => {
        ++loadVersion;
        panel = 'decisions';
        section = 'feedback';
        focusNext = true;
        writeRoute({ id: row.id, anchor: section });
        drawDetail(row);
      }, 'quiet'));
    }
    if (view.stop && row.status !== 'STOPPED') {
      const cancel = writeButton('取消工单', 'goal-stop', () =>
        approveAction('取消这张工单？', '取消后将结束本单后续工作。原单记录和已交付文件仍可查看。', '确认取消',
          () => perform(row, 'stop', {}, notice, '取消已登记。'), '保留工单'));
      cancel.classList.add('quiet');
      identity.append(cancel);
    }
    if (row.continuation?.round > 1 && row.continuation.request) {
      const brief = details('第 ' + row.continuation.round + ' 轮的要求', 'round-request');
      brief.append(el('p', row.continuation.request, 'goal-copy-block'));
      header.append(brief);
    }
    const workflow = workflowSteps(row, model);
    if (workflow) header.append(workflow);
    const canDecide = model.station === 'decision' && pref && !['PAUSED', 'STOPPED'].includes(row.status);
    const stagedKey = canDecide && !rejected ? stagedPreferenceKey(row, pref) : '';
    const directionKey = stagedKey && JSON.stringify([stagedKey, canSendText(row)]);
    // 同一版待定方向的表单和预览保持挂载，后台更新不重置阅读位置、选区和焦点。
    const keepDirection = directionKey && openDirection?.key === directionKey;
    const now = keepDirection ? openDirection.now : el('section', null, 'goal-now');
    if (formalModelInputConsent) {
      now.hidden = model.station !== 'decision' && connected &&
        !model.reason && !model.next && !view.decision_items?.length && !view.pause && !view.resume;
    }
    const summary = el('div');
    const nowTitle = el('h3', model.station === 'decision' ? '等你决定' : '现在与下一步');
    nowTitle.id = 'goal-section-decision';
    nowTitle.tabIndex = -1;
    summary.append(nowTitle);
    if (!connected) summary.append(el('p', '连接中断。操作暂停，正在核对工单状态。', 'goal-muted'));
    if (!rejected && model.reason) summary.append(el('p', model.reason));
    if (!rejected && model.next && model.next !== model.reason) summary.append(el('p', model.next, 'goal-muted'));
    for (const item of row.journey?.decision_items || []) copy(summary, item.label, item.text);
    if (keepDirection) now.firstChild.replaceWith(summary);
    else now.append(summary);
    if (model.station === 'decision') {
      if (canDecide && rejected) {
        const message = rejected === 403 ? '会话已失效。请重新打开原单，核对当前初稿。' :
          '这版初稿已更新或无法核对。重新打开原单可查看当前状态。';
        now.append(el('p', message, 'goal-feedback'), button('重新打开原单', () => location.reload()));
      } else if (keepDirection) {
        openDirection.row = row;
        for (const control of now.querySelectorAll('[data-goal-write]')) control.disabled = !connected || commandInFlight;
      } else if (directionKey) {
        const direction = { key: directionKey, now, row };
        openDirection = direction;
        sections.preferenceForm(row, pref, now, direction);
      } else if (pref && !['PAUSED', 'STOPPED'].includes(row.status)) sections.preferenceForm(row, pref, now);
      else if (needsModelConsent(row)) sections.authorizeIntake(row, now);
      else if (canSendText(row) && currentClarification(row)) sections.clarificationForm(row, now);
      else if (canSendText(row) && canRequestPlan(row)) sections.requestTeamPlan(row, now);
      else if (view.approve && row.approval_terms) sections.approval(row, now);
      else if (row.execution && canExtendBudget(row)) sections.budgetDecision(row, now);
      else if (view.artifact_review && panel !== 'artifacts') {
        now.append(button(model.anchor === 'blind-review' ? '查看匿名材料' : '查看当前候选', () => {
          ++loadVersion;
          panel = 'artifacts';
          section = model.anchor;
          focusNext = true;
          writeRoute({ id: row.id, anchor: section });
          drawDetail(row);
        }, 'primary'));
      } else if (panel !== 'decisions' && model.anchor === 'revisions' && canSendText(row) && canReviseAtDecision(row)) {
        now.append(button('补充条件', () => {
          ++loadVersion;
          panel = 'decisions';
          section = 'revisions';
          focusNext = true;
          writeRoute({ id: row.id, anchor: section });
          drawDetail(row);
        }, 'primary'));
      }
    }
    const oldControls = keepDirection ? now.querySelector('details[data-disclosure="controls"]') : null;
    oldControls?.remove();
    if (view.pause || view.resume) {
      const controls = details('工单操作', 'controls');
      const actions = el('div', null, 'goal-actions');
      const feedback = actionStatus(controls);
      const stopping = (row.execution?.status || row.execution_status) === 'stopping';
      if (view.pause && !stopping) {
        actions.append(writeButton('暂停此单', 'goal-pause', () =>
          perform(row, 'pause', {}, feedback, '已请求暂停，正在核对执行状态。')));
      }
      if (view.resume && !stopping) {
        actions.append(writeButton('继续此单', 'goal-resume', () =>
          perform(row, 'resume', {}, feedback, '继续请求已登记。')));
      }
      controls.append(actions);
      now.append(controls);
    }
    const nav = tabNav(row);
    const content = el('section', null, 'goal-content');
    content.id = 'goal-section-' + panel;
    content.setAttribute('aria-labelledby', 'goal-tab-' + panel);
    if (panel === 'progress') sections.displayProgress(row, content);
    else if (panel === 'artifacts') sections.displayArtifacts(row, content);
    else sections.displayDecisions(row, content);
    if (keepDirection) {
      main.firstChild.replaceWith(navigation);
      now.previousSibling.replaceWith(header);
      now.nextSibling.replaceWith(nav);
      main.lastChild.replaceWith(content);
    } else {
      if (!directionKey) openDirection = null;
      if (formalModelInputConsent && model.station === 'delivery' && panel === 'artifacts') {
        main.replaceChildren(navigation, header, nav, content, now);
      } else main.replaceChildren(navigation, header, now, nav, content);
    }
    restorePosition(main, saved);
    focusSection();
  }

  async function refresh({ background = false } = {}) {
    const isInactive = () => !root.isConnected || Boolean(root.closest('[hidden]')) || pageSuspended;
    if (commandInFlight || confirmBox.open || isInactive() || (background && activeRefreshVersion === loadVersion && activeRefreshVersion > 0)) return;
    streamRefreshPending = false;
    cancelActiveRefresh();
    const pass = ++loadVersion;
    activeRefreshVersion = pass;
    try {
      if (sessionExpired) {
        await raceWithCancelAndTimeout(renewSession?.(), pass);
        if (pass !== loadVersion || isInactive()) return;
        sessionExpired = false;
      }
      const result = await raceWithCancelAndTimeout(request(effectiveConfig.draftsEndpoint), pass);
      if (pass !== loadVersion || isInactive()) return;
      data = result;
      connected = true;
      onDraftsChange?.(result);
      checkedAt = new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
      for (const row of data.drafts || []) known.add(row.id);
      const urlState = route();
      if (!focused && !eventId && known.has(urlState.regular)) {
        focused = urlState.regular;
        activeRegular = '';
        focusNext = true;
        regularVisibility?.(false);
        syncStreamTarget();
      }
      if (eventId) {
        const polledEventId = eventId;
        const receipt = await raceWithCancelAndTimeout(call('event', { event_id: polledEventId }), pass);
        if (pass !== loadVersion || isInactive() || eventId !== polledEventId) return;
        if (receipt.ticket_id) { focusNext ||= !focused; focused = receipt.ticket_id; syncStreamTarget(); }
        const selecting = pendingTicketSelection(receipt);
        if (['DONE', 'REJECTED', 'NEEDS_ATTENTION', 'CANCELLED'].includes(receipt.state) && !selecting) {
          if (receipt.error || receipt.state !== 'DONE') notice.textContent = receipt.error || '请核对这次收件的状态。';
          eventId = '';
          writeRoute({ id: focused, anchor: section, replace: true });
        }
        if (!focused || selecting) { drawList(); drawDetail(undefined, receipt); return; }
      }
      drawList();
      const row = focused ? await raceWithCancelAndTimeout(call('get', { ticket_id: focused }), pass) : undefined;
      if (pass !== loadVersion || isInactive()) return;
      if (row?.id === focused) cache.set(row.id, row);
      drawDetail(row?.id === focused ? row : undefined);
    } catch (error) {
      if (error?.aborted || pass !== loadVersion || isInactive()) return;
      connected = false;
      drawList();
      drawDetail(cache.get(focused));
      if (!data || (focused && !cache.has(focused))) notice.textContent = error.message;
    } finally {
      if (activeRefreshVersion === pass) {
        activeRefreshVersion = 0;
        refreshAbort = null;
        drainStreamRefresh();
      }
    }
  }

  showFilters();
  search.oninput = drawList;
  if (formalModelInputConsent) {
    const banner = el('header', null, 'goal-book-title');
    banner.append(el(inlineShell ? 'h2' : 'h1', '团队工单簿'));
    const bookActions = el('div', null, 'goal-book-actions');
    if (inlineShell && onReturnHome) {
      const backHome = button('← 工作台首页', closeToHome, 'quiet');
      backHome.id = 'goal-ledger-home';
      bookActions.append(backHome);
    }
    if (onNewTicket) {
      const createBtn = button('＋ 新建工单', () => onNewTicket(), 'primary');
      createBtn.id = 'goal-ledger-new';
      bookActions.append(createBtn);
    } else if (!inlineShell) {
      const createLink = el('a', '＋ 新建工单', 'goal-button primary');
      createLink.id = 'goal-ledger-new';
      createLink.href = '/?new=1#tasks';
      bookActions.append(createLink);
    }
    if (bookActions.childElementCount) banner.append(bookActions);
    sidebar.append(banner);
    filterBar.setAttribute('role', 'group');
    filterBar.setAttribute('aria-label', '按工单状态筛选');
  }
  queueHead.append(search, filterBar, connection);
  sidebar.append(queueHead, queueBox);
  root.classList.add('goal-team');
  if (formalModelInputConsent) root.classList.add('goal-formal');
  if (inlineShell) root.classList.add('goal-inline');
  root.replaceChildren(notice, sidebar, main, confirmBox);
  if (!inlineShell) root.hidden = false;
  const handlePopstate = () => syncRoute({ fromPopstate: true });
  window.addEventListener('popstate', handlePopstate);
  streamClient = createOuterStreamClient({
    baseEndpoint: effectiveConfig.streamEndpoint || '/api/outer/stream',
    onSnapshot: (payload, streamTicket) => {
      if (!streamActive || streamTicket !== focused || document.hidden || !root.isConnected || root.closest('[hidden]')) return;
      if (payload?.enabled !== true || !Array.isArray(payload.drafts) || (focused && payload.ticket?.id !== focused)) return;
      const key = outerSnapshotKey(payload);
      if (streamReady && key === streamKey) return;
      streamReady = true;
      streamKey = key;
      // 推送仅提示重读。手动请求、推送和写操作的到达顺序不能代替服务端的当前状态。
      streamRefreshPending = true;
      drainStreamRefresh();
    },
    onStateChange: ({ connected }) => {
      if (!connected) streamReady = false;
    },
  });
  const handleVisible = () => {
    syncStreamTarget();
    if (!document.hidden) refresh({ background: true });
  };
  const handlePageHide = () => { pageSuspended = true; stopStream(); cancelActiveRefresh(); };
  const handlePageShow = () => { pageSuspended = false; handleVisible(); };
  document.addEventListener('visibilitychange', handleVisible);
  window.addEventListener('pagehide', handlePageHide);
  window.addEventListener('pageshow', handlePageShow);
  const timer = setInterval(() => {
    if (!root.isConnected) {
      clearInterval(timer);
      stopStream();
      document.removeEventListener?.('visibilitychange', handleVisible);
      window.removeEventListener?.('popstate', handlePopstate);
      window.removeEventListener?.('pagehide', handlePageHide);
      window.removeEventListener?.('pageshow', handlePageShow);
      return;
    }
    syncStreamTarget();
    // SSE 已连通且不在事件收件轮询状态时跳过定时轮询；断线或收件中则自动降级保底刷新
    if (!document.hidden && (!streamReady || !connected || streamRefreshPending || Boolean(eventId))) {
      refresh({ background: true });
    }
  }, 5000);
  syncRoute({ fromPopstate: false });
  syncStreamTarget();

  return {
    refresh,
    hasTicket: id => known.has(id),
    open,
    openLedger,
    deactivate,
    closeToHome,
    applyInitialData: draftsResult => {
      if (!draftsResult || !Array.isArray(draftsResult.drafts)) return;
      data = draftsResult;
      connected = true;
      for (const row of data.drafts) known.add(row.id);
      drawList();
    },
    showRegular: id => {
      if (activeRegular === id) return;
      resetConfirm();
      cancelActiveRefresh();
      ++loadVersion;
      activeRegular = id;
      focused = '';
      eventId = '';
      focusNext = false;
      regularVisibility?.(true);
      drawList();
      drawDetail();
      syncStreamTarget();
    },
    register: result => {
      resetConfirm();
      cancelActiveRefresh();
      ++loadVersion;
      focused = result.ticket_id || '';
      eventId = result.event_id || '';
      activeRegular = '';
      panel = 'progress';
      section = 'progress';
      focusNext = true;
      writeRoute({ id: focused, event: eventId, anchor: section });
      regularVisibility?.(false);
      viewChanged?.();
      drawList();
      drawDetail(cache.get(focused));
      syncStreamTarget();
      refresh();
    },
    setRegular: (rows, fresh) => {
      for (const row of rows) if (row.goal_execution?.outer) known.add(row.id);
      if (activeRegular && known.has(activeRegular)) {
        focused = activeRegular;
        activeRegular = '';
        focusNext = true;
        regularVisibility?.(false);
        writeRoute({ id: focused, anchor: section, replace: true });
        syncStreamTarget();
        refresh();
      }
      regular = rows.filter(row => !row.goal_execution?.outer).map(row => {
        const station = row.station || 'unknown';
        const stationAnchors = { decision: 'approval', delivery: 'artifacts', flight: 'progress', dock: 'progress', unknown: 'progress' };
        const actions = { decision: '查看待办', delivery: '查看交付', flight: '看进度', dock: '查看工单', unknown: '查看原因' };
        return {
          id: row.id, title: row.name, label: row.status_label, station, anchor: stationAnchors[station], action: actions[station],
          reason: row.reason, at: row.updated_at || row.created_at || '', waitingSince: row.decision_since || row.updated_at || row.created_at || '', due: '', regular: true,
        };
      });
      regularFresh = fresh;
      drawList();
    },
  };
}
