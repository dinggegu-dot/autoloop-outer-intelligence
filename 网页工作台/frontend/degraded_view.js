// 团队工单独立只读降级视图：完整脚本加载失败时保障查单、收件回执与交付核对，并严格遵守盲评锁票前保密边界。

import { canReadPriorDeliveries, isProtectedBlindCandidate } from './blind_visibility.js';
import { outerCommandUrl } from './config.js';

export async function renderDegradedGoalView(outer, {
  config,
  request,
  byId = id => document.getElementById(id),
  form = byId('new'),
  notice = () => {},
  onDeferExecutionRefresh = () => {},
  onOpenExecution = () => {},
} = {}) {
  const host = byId('goal-team');
  if (!host) return { deferExecutionRefresh: false };
  const node = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
  const allowPlainCreation = Boolean(config?.allowPlainCreation);

  host.hidden = false;
  host.replaceChildren();
  const section = document.createElement('section');
  section.id = 'goal-degraded-view';
  const head = node('h2', '团队工单降级视图');
  const tip = node('p', '完整团队界面脚本暂时未能加载，已切换为独立只读降级视图以保障查单与交付核对。');
  const actions = document.createElement('p');
  const retry = node('button', '重新加载完整工作台');
  retry.type = 'button';
  retry.onclick = () => location.reload();
  const homeLink = node('a', '返回工作台首页');
  homeLink.href = '/#tasks';
  actions.append(retry, document.createTextNode(' '), homeLink);
  if (!allowPlainCreation) {
    const plainLink = node('a', '新建普通工单（返回主工作台）');
    plainLink.href = '/?new=plain#tasks';
    actions.append(document.createTextNode(' '), plainLink);
  }
  section.append(head, tip, actions);

  const params = new URLSearchParams(location.search);
  const goalId = params.get('goal') || '';
  const eventId = params.get('outer_event') || '';
  const station = params.get('station') || '';
  const drafts = Array.isArray(outer?.drafts) ? outer.drafts : [];

  if (goalId) {
    let row = drafts.find(item => item?.id === goalId) || null;
    try { row = await request(outerCommandUrl(config, 'get'), { ticket_id: goalId }); } catch {}
    if (row) {
      const title = row.title || row.name || row.goal_contract?.goal_statement || row.summary || goalId;
      section.append(node('h3', title), node('p', '工单号：' + row.id + ' · 状态：' + (row.status || '待核对')));
      if (row.summary) section.append(node('p', row.summary));
      const progressText = row.journey?.instruction || row.journey?.reason;
      if (progressText) section.append(node('p', '当前进展：' + progressText));
      if (row.journey?.next) section.append(node('p', '下一步：' + row.journey.next));
      const currentCandidates = [];
      const seenKeys = new Set();
      const addCandidate = cand => {
        if (!cand || typeof cand !== 'object') return;
        const key = (cand.assignment || '') + '|' + (cand.artifact_sha256 || '');
        if (key !== '|' && seenKeys.has(key)) return;
        if (key !== '|') seenKeys.add(key);
        currentCandidates.push(cand);
      };
      for (const cand of (row.execution?.goal_execution?.artifact_reviews || [])) addCandidate(cand);
      if (row.execution?.goal_delivery) addCandidate(row.execution.goal_delivery);
      if (canReadPriorDeliveries(row)) {
        for (const cand of (row.prior_deliveries || [])) addCandidate(cand);
      }
      for (const cand of currentCandidates) {
        const seq = cand?.sequence != null ? ('交付 v' + cand.sequence) : '交付候选';
        if (isProtectedBlindCandidate(row, cand)) {
          section.append(node('p', seq + '：当前处于盲评锁票前保护状态，已隐藏原始文件与归档摘要；请重新加载完整工作台完成匿名对照并锁票后再查看。'));
          continue;
        }
        const fileEntries = Object.entries(cand?.files || {});
        if (fileEntries.length) {
          for (const [fpath, sha] of fileEntries) {
            section.append(node('p', seq + ' 文件：' + fpath + (typeof sha === 'string' ? ('（摘要 ' + sha.slice(0, 16) + '）') : '')));
          }
        } else if (cand?.artifact_sha256) {
          section.append(node('p', seq + ' 归档摘要：' + String(cand.artifact_sha256).slice(0, 16)));
        }
      }
    } else {
      section.append(node('p', '未找到指定团队工单：' + goalId));
    }
    const ledgerLink = node('a', '查看全部团队工单');
    ledgerLink.href = '/workbench';
    section.append(ledgerLink);
  } else if (eventId) {
    let receipt = null;
    try { receipt = await request(outerCommandUrl(config, 'event'), { event_id: eventId }); } catch {}
    if (receipt) {
      section.append(node('h3', '收件回执 ' + eventId), node('p', '状态：' + (receipt.state || '处理中')));
      if (receipt.ticket_id) {
        const openLink = node('a', '打开已关联工单 ' + receipt.ticket_id);
        openLink.href = '?goal=' + encodeURIComponent(receipt.ticket_id);
        section.append(openLink);
      }
    } else {
      section.append(node('p', '暂无法读取收件回执：' + eventId));
    }
  } else {
    const listTitle = node('h3', station ? ('团队工单（筛选：' + station + '）') : '团队工单列表');
    section.append(listTitle);
    const degradedStation = item => {
      if (item?.needs_model_consent === true && !['PAUSED', 'STOPPED'].includes(item?.status)) return 'decision';
      return item?.journey?.station || '';
    };
    const filtered = station ? drafts.filter(item => degradedStation(item) === station) : drafts;
    if (station) {
      const clearLink = node('a', '清除筛选 · 查看全部团队工单');
      clearLink.href = location.pathname || '/workbench';
      section.append(clearLink);
    }
    if (!filtered.length) {
      section.append(node('p', '当前没有可展示的团队工单。'));
    } else {
      const ul = document.createElement('ul');
      for (const item of filtered) {
        const li = document.createElement('li');
        const link = node('a', (item.title || item.name || item.summary || item.id) + ' · ' + (item.status || ''));
        link.href = '?goal=' + encodeURIComponent(item.id);
        li.append(link);
        ul.append(li);
      }
      section.append(ul);
    }
  }
  host.append(section);

  const workflowEl = form?.elements?.workflow;
  if (workflowEl) { workflowEl.checked = false; workflowEl.disabled = true; }
  const optIn = byId('outer-opt-in'); if (optIn) optIn.hidden = true;
  const consentField = byId('router-consent-field'); if (consentField) consentField.hidden = true;
  const consent = byId('router-consent'); if (consent) { consent.checked = false; consent.disabled = true; consent.required = false; }
  const goalMsg = byId('goal-entry-message'); if (goalMsg) goalMsg.hidden = true;
  const fallbackBox = byId('router-team-fallback'); if (fallbackBox) fallbackBox.hidden = true;
  const submitBtn = byId('create-task-submit'); if (submitBtn) submitBtn.textContent = '登记任务';

  const executionBox = byId('execution');
  const launch = byId('launch');
  const isDeepLink = Boolean(goalId || eventId);
  const canCreatePlain = allowPlainCreation && outer?.workbench_entry !== false;
  let deferExecutionRefresh = false;

  if (isDeepLink && !params.has('task')) {
    deferExecutionRefresh = true;
    onDeferExecutionRefresh(true);
    if (executionBox) {
      executionBox.hidden = false;
      executionBox.open = false;
      executionBox.ontoggle = () => {
        if (executionBox.open && deferExecutionRefresh) {
          deferExecutionRefresh = false;
          onDeferExecutionRefresh(false);
          onOpenExecution();
        }
      };
    }
  } else {
    deferExecutionRefresh = false;
    onDeferExecutionRefresh(false);
    if (canCreatePlain && executionBox) {
      executionBox.hidden = false;
      executionBox.open = true;
    }
  }

  if (canCreatePlain) {
    if (launch) {
      launch.hidden = false;
      launch.textContent = '＋ 新建普通工单';
      launch.onclick = () => { form.hidden = false; form.elements?.goal?.focus?.(); };
    }
    if (form) {
      form.hidden = isDeepLink;
      if (!form.hidden && params.has('new')) form.elements?.goal?.focus?.();
    }
    notice('完整团队脚本暂不可用，已以独立降级视图展示团队工单；普通工单仍可正常新建与查看。');
  } else {
    if (launch) launch.hidden = true;
    if (form) form.hidden = true;
    notice(allowPlainCreation
      ? '完整团队脚本暂不可用，已以独立降级视图展示团队工单；当前入口未开放建单。'
      : '完整团队脚本暂不可用，已以独立降级视图展示团队工单；如需新建普通工单请返回主工作台。');
  }
  return { deferExecutionRefresh };
}
