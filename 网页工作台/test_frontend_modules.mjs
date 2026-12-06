import { test } from 'node:test';
import assert from 'node:assert/strict';

import { createApiClient } from './frontend/api.js';
import { computeLineDiff, diffFileEntries, formatReturnQuote, mountArtifactDiffViewer, readArtifactTextPrefix } from './frontend/artifact_diff.js';
import { FORMAL_CANARY_CONFIG, STANDALONE_CONFIG, outerCommandUrl, taskArtifactUrl } from './frontend/config.js';
import { formatDecisionBoardSummary, mountDecisionBoard } from './frontend/decision_board.js';
import { renderDegradedGoalView } from './frontend/degraded_view.js';
import { mountFormalShellDom } from './frontend/formal_dom.js';
import { mountFormalIntake } from './frontend/formal_intake.js';
import { createLazyCallHistory, mountFormalGoalQueue } from './frontend/home_queue.js';
import { formatLocalRefsBlock, isSensitiveLocalName, mountLocalRefPicker } from './frontend/local_refs.js';
import { buildStreamUrl, createOuterStreamClient, formatElapsedSeconds } from './frontend/sse_client.js';
import { mountTeamStatsPanel } from './frontend/team_stats_panel.js';
import { createTeamDefaultsSync, teamUsesAntigravity } from './frontend/team_defaults.js';
import { ordinaryHomeList, projectFormalOrdinaryDecisions } from './frontend/ticket_projection.js';
import { buildCodexAuditPrompt, createTicketSectionRenderers, parseClarificationOptions } from './frontend/ticket_sections.js';
import { BUILTIN_TEMPLATES, createTemplateStore, extractCloneConfig } from './frontend/ticket_templates.js';
import { nextAction, queueFor } from './task_presentation.js';

function makeDomNode(tag = 'div', id = '', cls = '') {
  const listeners = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: cls,
    hidden: false,
    open: false,
    checked: false,
    disabled: false,
    required: false,
    value: '',
    href: '',
    type: '',
    textContent: '',
    dataset: {},
    children: [],
    parentNode: null,
    isConnected: true,
    next: null,
    removed: false,
    attributes: new Map(),
    classList: {
      _s: new Set(cls ? cls.split(/\s+/) : []),
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      toggle(c, f) { if (f) this._s.add(c); else this._s.delete(c); },
    },
    setAttribute(k, v) { this.attributes.set(k, String(v)); },
    removeAttribute(k) { this.attributes.delete(k); },
    append(...nodes) {
      for (const n of nodes) {
        if (n && typeof n === 'object') {
          n.parentNode = this;
          this.children.push(n);
        }
      }
    },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
    after(...nodes) {
      this.next = nodes[0] || null;
      if (this.parentNode) {
        const idx = this.parentNode.children.indexOf(this);
        for (const n of nodes) if (n && typeof n === 'object') n.parentNode = this.parentNode;
        this.parentNode.children.splice(idx + 1, 0, ...nodes);
      }
    },
    before(...nodes) {
      if (this.parentNode) {
        const idx = this.parentNode.children.indexOf(this);
        for (const n of nodes) if (n && typeof n === 'object') n.parentNode = this.parentNode;
        this.parentNode.children.splice(idx, 0, ...nodes);
      }
    },
    remove() {
      this.removed = true;
      if (this.parentNode) {
        const idx = this.parentNode.children.indexOf(this);
        if (idx >= 0) this.parentNode.children.splice(idx, 1);
      }
    },
    addEventListener(t, fn) { (listeners.get(t) || listeners.set(t, []).get(t)).push(fn); },
    async dispatch(t, ev = {}) {
      for (const fn of (listeners.get(t) || [])) {
        await fn({ target: this, button: 0, preventDefault() {}, ...ev });
      }
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const match = n => {
        if (!n || typeof n !== 'object' || !n.tagName) return false;
        if (sel.startsWith('#')) return n.id === sel.slice(1);
        if (sel.startsWith('.')) {
          const name = sel.slice(1);
          return n.classList?._s?.has(name) || String(n.className || '').split(/\s+/).includes(name);
        }
        if (sel === '[role=status]') return n.attributes?.get('role') === 'status';
        if (sel === '[data-desk-list]') return 'deskList' in (n.dataset || {});
        if (sel === '[data-home-key]') return 'homeKey' in (n.dataset || {});
        if (sel === '[type=submit]') return n.type === 'submit';
        return n.tagName === sel.toUpperCase();
      };
      const walk = n => {
        for (const c of (n.children || [])) {
          if (match(c)) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    },
    closest(sel) {
      let cur = this;
      while (cur) {
        if (sel === '.view-panel' && cur.classList?._s?.has('view-panel')) return cur;
        if (sel === '[data-summary-action]' && 'summaryAction' in (cur.dataset || {})) return cur;
        if (sel === '[hidden]' && cur.hidden) return cur;
        if (sel === '.wb-actions' && cur.classList?._s?.has('wb-actions')) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    contains(node) {
      let cur = node;
      while (cur) { if (cur === this) return true; cur = cur.parentNode; }
      return false;
    },
    collectText() {
      return [this.textContent, ...(this.children || []).map(c => c?.collectText ? c.collectText() : (c?.textContent || ''))].join('\n');
    },
    findLinks() {
      const out = this.tagName === 'A' ? [this] : [];
      for (const c of (this.children || [])) if (c?.findLinks) out.push(...c.findLinks());
      return out;
    },
    focus() {},
    scrollIntoView() {},
    close() { this.open = false; },
  };
  return el;
}

test('显式入口配置区分独立与正式灰度接口前缀与能力开关', () => {
  assert.equal(STANDALONE_CONFIG.allowPlainCreation, true);
  assert.equal(STANDALONE_CONFIG.formalModelInputConsent, false);
  assert.equal(outerCommandUrl(STANDALONE_CONFIG, 'get'), '/api/outer/get');
  assert.equal(taskArtifactUrl(STANDALONE_CONFIG, 'wb-1', { path: 'a.md' }), '/api/tasks/wb-1/artifact?path=a.md');

  assert.equal(FORMAL_CANARY_CONFIG.allowPlainCreation, false);
  assert.equal(FORMAL_CANARY_CONFIG.formalModelInputConsent, true);
  assert.equal(outerCommandUrl(FORMAL_CANARY_CONFIG, 'get'), '/api/outer-canary/get');
  assert.equal(FORMAL_CANARY_CONFIG.draftsEndpoint, '/api/outer-canary/drafts');
  assert.equal(taskArtifactUrl(FORMAL_CANARY_CONFIG, 'wb-1', { path: 'a.md' }), '/api/outer-canary/tasks/wb-1/artifact?path=a.md');
});

test('统一 api.js 放行 calls 数组响应，拦截异常数组并支持 403 会话续期重试', async () => {
  const callsApi = createApiClient({
    getCsrf: () => 'tok-1',
    fetchImpl: async () => ({ ok: true, status: 200, async json() { return [{ id: 'call-1' }]; } }),
  });
  assert.equal((await callsApi.request('/api/outer/calls', { ticket_id: 'wb-1' }))[0].id, 'call-1');
  assert.equal((await callsApi.request('/api/outer-canary/calls', { ticket_id: 'wb-1' }))[0].id, 'call-1');
  assert.equal((await callsApi.request('/api/outer/calls?ts=1', { ticket_id: 'wb-1' }))[0].id, 'call-1');
  for (const [path, body] of [
    ['/api/tasks', { name: 'x' }],
    ['/api/outer/team-options', undefined],
    ['/api/outer-canary/team-options', undefined],
    ['/api/outer/get', { ticket_id: 'wb-1' }],
    ['/api/outer/call', { ticket_id: 'wb-1', call_id: 'call-1' }],
  ]) {
    await assert.rejects(() => callsApi.request(path, body), /响应未完整送达/);
  }

  let csrf = 'stale-csrf';
  let postAttempts = 0;
  const seen = [];
  const retryApi = createApiClient({
    getCsrf: () => csrf,
    setCsrf: v => { csrf = v; },
    fetchImpl: async (url, opts) => {
      seen.push({ url, csrf: opts?.headers?.['X-Odyssey-CSRF'] || null, body: opts?.body || null });
      if (url === '/api/session') return { ok: true, status: 200, async json() { return { csrf: 'fresh-csrf' }; } };
      postAttempts += 1;
      if (postAttempts === 1) return { ok: false, status: 403, async json() { return { error: '会话已过期' }; } };
      return { ok: true, status: 200, async json() { return { ticket_id: 'wb-recovered', ok: true }; } };
    },
  });
  const frozenBody = { workflow: 'outer', name: '恢复单', goal: '测试续期', request_id: 'req-keep-1' };
  const res = await retryApi.request('/api/tasks', frozenBody);
  assert.equal(res.ticket_id, 'wb-recovered');
  assert.equal(csrf, 'fresh-csrf');
  assert.deepEqual(seen.map(c => c.url), ['/api/tasks', '/api/session', '/api/tasks']);
  assert.equal(seen[0].csrf, 'stale-csrf');
  assert.equal(seen[2].csrf, 'fresh-csrf');
  assert.equal(seen[2].body, JSON.stringify(frozenBody));
});

test('team_defaults.js 单调版本守卫、延迟保存/409 冲突保护与旧本机配置迁移', () => {
  const v2 = { lead: { runtime: 'codex-app-server', model: 'gpt-6.2-sol', effort: '' } };
  const v3 = { lead: { runtime: 'antigravity-cli', model: 'gemini-2.5-pro', effort: '' } };
  const v5 = { lead: { runtime: 'codex-app-server', model: 'gpt-6.2-astra', effort: '' } };
  const storageMap = new Map();
  const storage = {
    getItem: k => storageMap.has(k) ? storageMap.get(k) : null,
    setItem: (k, v) => storageMap.set(k, v),
    removeItem: k => storageMap.delete(k),
  };
  const appliedHistory = [];
  let defaultDirty = false;
  let profileDirty = false;
  let consentChecked = false;
  let consentTitle = '';

  const sync = createTeamDefaultsSync({
    request: async () => ({}),
    config: FORMAL_CANARY_CONFIG,
    storageKey: 'autoloop.team.test',
    storage,
    getTeamProfile: () => ({ isDirty: () => profileDirty, apply: v => appliedHistory.push(v) }),
    getDefaultTeamControl: () => ({ isDirty: () => defaultDirty }),
    summarizeFn: choices => ({ detail: teamUsesAntigravity(choices) ? 'Google Antigravity' : 'Codex' }),
    onStateChange: () => {
      const next = '发送给 ' + (teamUsesAntigravity(sync.savedRoles) ? 'Codex 和 Google Antigravity' : 'Codex');
      if (consentTitle !== next) {
        consentChecked = false;
        consentTitle = next;
      }
    },
  });

  // 1) GET v3（含 Google Antigravity）
  sync.applyAuthoritativeDefaults(v3, 3, { mode: 'get', authoritative: true });
  assert.equal(sync.savedVersion, 3);
  assert.deepEqual(sync.savedRoles, v3);
  consentChecked = true;

  // 2) 延迟到达的旧版保存回执 v2 不得回退 v3 或清空发送许可
  const saveRes = sync.applyAuthoritativeDefaults(v2, 2, { mode: 'save', authoritative: true });
  assert.equal(saveRes.stale, true);
  assert.equal(sync.savedVersion, 3);
  assert.deepEqual(sync.savedRoles, v3);
  assert.equal(JSON.parse(storageMap.get('autoloop.team.test')).lead.runtime, 'antigravity-cli');
  assert.equal(appliedHistory.length, 0);
  assert.equal(consentChecked, true);
  assert.equal(sync.editorVersion, 2);
  assert.equal(sync.pendingConflictVersion, 3);

  // 3) 延迟到达的旧版 409 冲突回执同样不得回退 v3
  const conflictRes = sync.applyAuthoritativeDefaults(v2, 2, { mode: 'conflict', authoritative: true });
  assert.equal(conflictRes.stale, true);
  assert.equal(sync.savedVersion, 3);
  assert.equal(sync.pendingConflictVersion, 3);
  assert.equal(consentChecked, true);

  // 4) teamProfile GET 不推进 editorVersion，仅 defaultTeam 自身加载推进
  sync.editorVersion = 1;
  sync.pendingConflictVersion = null;
  sync.applyAuthoritativeDefaults(v3, 4, { mode: 'get', authoritative: true, source: 'teamProfile' });
  assert.equal(sync.savedVersion, 4);
  assert.equal(sync.editorVersion, 1);
  sync.applyAuthoritativeDefaults(v3, 4, { mode: 'get', authoritative: true, source: 'defaultTeam' });
  assert.equal(sync.editorVersion, 4);

  // 5) 单单修改（profileDirty=true）在 409 冲突下不被覆盖
  profileDirty = true;
  const beforeApply = appliedHistory.length;
  sync.applyAuthoritativeDefaults(v5, 5, { mode: 'conflict', authoritative: true });
  assert.equal(sync.savedVersion, 5);
  assert.equal(appliedHistory.length, beforeApply);

  // 6) 默认小队待迁移（defaultDirty=true）保护本机 localStorage
  const legacyLocal = { implementer: { runtime: 'codex-app-server', model: 'gpt-6.2-astra', effort: '' } };
  storageMap.set('autoloop.team.test', JSON.stringify(legacyLocal));
  defaultDirty = true;
  sync.applyAuthoritativeDefaults(v5, 6, { mode: 'get', authoritative: true, source: 'teamProfile' });
  assert.deepEqual(JSON.parse(storageMap.get('autoloop.team.test')), legacyLocal);

  // 7) 首次加载未迁移配置时绑定 editorVersion=0，后续脏态重载保留 0
  sync.savedVersion = null;
  sync.editorVersion = null;
  sync.pendingConflictVersion = null;
  sync.applyAuthoritativeDefaults(null, 0, { mode: 'get', authoritative: false, source: 'defaultTeam' });
  assert.equal(sync.editorVersion, 0);
  sync.applyAuthoritativeDefaults(v5, 1, { mode: 'get', authoritative: true, source: 'defaultTeam' });
  assert.equal(sync.editorVersion, 0);
});

test('team_defaults.js 保存收到 409 后保留草稿，确认前不发请求', async () => {
  const draft = { lead: { runtime: 'codex-app-server', model: 'gpt-6.2-astra', effort: '' } };
  const latest = { lead: { runtime: 'codex-app-server', model: 'gpt-6.2-sol', effort: 'high' } };
  const requests = [];
  let confirmed = false;
  const sync = createTeamDefaultsSync({
    config: FORMAL_CANARY_CONFIG,
    storage: null,
    confirmFn: () => confirmed,
    getDefaultTeamControl: () => ({ isDirty: () => true }),
    request: async (_, body) => {
      requests.push(body);
      if (body.expected_version === 2) {
        throw Object.assign(Error('版本冲突'), {
          status: 409,
          payload: { conflict: true, saved_defaults: latest, saved_defaults_version: 3 },
        });
      }
      assert.equal(body.expected_version, 3);
      return { saved_defaults: body.team_roles, saved_defaults_version: 4 };
    },
  });
  sync.adoptServerDefaults({ saved_defaults: null, saved_defaults_configured: true, saved_defaults_version: 2 }, 'defaultTeam');

  await assert.rejects(() => sync.saveDefaults(draft), /您的未保存修改已保留/);
  assert.equal(sync.editorVersion, 2);
  assert.equal(sync.savedVersion, 3);
  assert.deepEqual(sync.savedRoles, latest);
  await assert.rejects(() => sync.saveDefaults(draft), /已取消覆盖/);
  assert.equal(requests.length, 1);

  confirmed = true;
  assert.equal((await sync.saveDefaults(draft)).synced, true);
  assert.deepEqual(requests.map(({ team_roles, expected_version }) => [team_roles, expected_version]), [[draft, 2], [draft, 3]]);
  assert.equal(sync.editorVersion, 4);
  assert.equal(sync.pendingConflictVersion, null);
});

test('degraded_view.js 按显式配置渲染正式/独立降级视图，严格保护盲评锁票前隐私与自动交付去重', async () => {
  const prevDoc = globalThis.document;
  const prevLoc = globalThis.location;
  globalThis.document = {
    createElement: tag => makeDomNode(tag),
    createTextNode: text => ({ textContent: text }),
  };
  try {
    const run = async (config, search, handler, outer = { enabled: true, drafts: [] }, extra = {}) => {
      globalThis.location = { pathname: '/workbench', search, reload() {} };
      const host = makeDomNode('div', 'goal-team'); host.hidden = true;
      const form = extra.form || makeDomNode('form', 'new'); form.hidden = false;
      const launch = extra.launch || Object.assign(makeDomNode('button', 'launch'), { hidden: true });
      const nodes = { 'goal-team': host, launch, ...extra };
      let noticeText = '';
      const res = await renderDegradedGoalView(outer, {
        config,
        request: handler,
        byId: id => nodes[id] || null,
        form,
        notice: t => { noticeText = t; },
      });
      return { host, form, launch, noticeText, rendered: host.collectText(), links: host.findLinks(), ...res };
    };

    // 1) 正式灰度深链走 /api/outer-canary/get，展示去重后的签收版本号与返回主工作台普通建单链接
    const rDedup = await run(FORMAL_CANARY_CONFIG, '?goal=wb-auto-8', async (path, body) => {
      assert.equal(path, '/api/outer-canary/get');
      assert.equal(body.ticket_id, 'wb-auto-8');
      return {
        id: 'wb-auto-8', title: '去重交付工单', status: 'AUTHORIZED',
        journey: { station: 'delivery', instruction: '已完成独立验收，可查看归档交付。' },
        execution: {
          status: 'completed',
          goal_delivery: { assignment: 'assign-dup-1', artifact_sha256: 'aaaabbbbccccdddd', files: { 'out/report.md': '1111222233334444' } },
          goal_execution: {
            artifact_reviews: [
              { assignment: 'assign-dup-1', sequence: 2, state: 'accepted', artifact_sha256: 'aaaabbbbccccdddd', files: { 'out/report.md': '1111222233334444' } },
            ],
          },
        },
      };
    });
    assert.equal((rDedup.rendered.match(/out\/report\.md/g) || []).length, 1);
    assert.match(rDedup.rendered, /交付 v2 文件：out\/report\.md/);
    assert.match(rDedup.rendered, /当前进展：已完成独立验收/);
    assert.ok(rDedup.links.some(a => a.href === '/?new=plain#tasks'));
    assert.equal(rDedup.form.hidden, true);
    assert.equal(rDedup.deferExecutionRefresh, true);

    // 2) 盲评锁票前隐去原始文件、归档摘要及历史交付；锁票后恢复展示
    const blindPayload = {
      id: 'wb-blind-1', title: '盲评对照工单', status: 'AUTHORIZED',
      journey: { station: 'decision', instruction: '请逐例比较匿名回应，锁定评价后再决定是否签收。' },
      acceptance_contract: { criteria: [{ required: true, verifier_id: 'blind-projection' }] },
      blind_review: { candidate: 'cand-secret-1', artifact_sha256: '9999aaaa8888bbbb', status: 'awaiting_ballot', current: true },
      prior_deliveries: [{ sequence: 1, state: 'accepted', artifact_sha256: '1111222233334444', files: { 'prior/secret.md': '5555666677778888' } }],
      execution: {
        status: 'awaiting_artifact_review',
        goal_execution: {
          artifact_reviews: [
            { assignment: 'cand-secret-1', sequence: 2, state: 'pending', artifact_sha256: '9999aaaa8888bbbb', files: { 'secret/team_answer.md': 'abcd1234ef567890' } },
          ],
        },
      },
    };
    const rBlindPre = await run(FORMAL_CANARY_CONFIG, '?goal=wb-blind-1', async () => blindPayload);
    assert.doesNotMatch(rBlindPre.rendered, /secret\/team_answer\.md/);
    assert.doesNotMatch(rBlindPre.rendered, /9999aaaa8888bbbb/);
    assert.doesNotMatch(rBlindPre.rendered, /prior\/secret\.md/);
    assert.match(rBlindPre.rendered, /盲评锁票前保护状态/);

    const rBlindPost = await run(FORMAL_CANARY_CONFIG, '?goal=wb-blind-1', async () => ({
      ...blindPayload,
      blind_review: { ...blindPayload.blind_review, status: 'locked' },
    }));
    assert.match(rBlindPost.rendered, /交付 v2 文件：secret\/team_answer\.md/);

    // 3) ?outer_event 走 /api/outer-canary/event
    const rEvt = await run(FORMAL_CANARY_CONFIG, '?outer_event=evt-9', async (path, body) => {
      assert.equal(path, '/api/outer-canary/event');
      assert.equal(body.event_id, 'evt-9');
      return { event_id: 'evt-9', state: 'DONE', ticket_id: 'wb-fallback-42' };
    });
    assert.match(rEvt.rendered, /收件回执 evt-9/);
    assert.match(rEvt.rendered, /打开已关联工单 wb-fallback-42/);

    // 4) 独立工作台首页降级开放普通建单；workbench_entry=false 时关闭表单
    const wf = { checked: true, disabled: false };
    const formOpen = Object.assign(makeDomNode('form'), { elements: { workflow: wf, goal: { focus() {} } } });
    const execBox = Object.assign(makeDomNode('details'), { hidden: true, open: false });
    const rStandalone = await run(STANDALONE_CONFIG, '', async () => ({}), { enabled: true, drafts: [] }, {
      form: formOpen, execution: execBox,
    });
    assert.equal(rStandalone.form.hidden, false);
    assert.equal(wf.disabled, true);
    assert.equal(execBox.open, true);

    const rClosed = await run(STANDALONE_CONFIG, '', async () => ({}), { enabled: true, workbench_entry: false, drafts: [] });
    assert.equal(rClosed.form.hidden, true);
    assert.match(rClosed.noticeText, /未开放建单/);

    // 5) ?station=decision 纳入 needs_model_consent 有效草稿、排除 STOPPED
    const rStation = await run(FORMAL_CANARY_CONFIG, '?station=decision', async () => ({}), {
      enabled: true,
      drafts: [
        { id: 'wb-consent-1', title: '待授权渠道草稿', status: 'DRAFT', needs_model_consent: true, journey: { station: 'flight' } },
        { id: 'wb-stopped-1', title: '已取消旧草稿', status: 'STOPPED', needs_model_consent: true, journey: { station: 'dock' } },
      ],
    });
    assert.match(rStation.rendered, /待授权渠道草稿/);
    assert.doesNotMatch(rStation.rendered, /已取消旧草稿/);
    assert.ok(rStation.links.some(a => a.textContent.includes('清除筛选') && a.href === '/workbench'));
  } finally {
    globalThis.document = prevDoc;
    globalThis.location = prevLoc;
  }
});

test('formal_intake.js 支持目录失败显式系统默认回退、冻结重试保护与重新同步恢复', async () => {
  const prevDoc = globalThis.document;
  const prevLoc = globalThis.location;
  const byId = new Map();
  const reg = el => { if (el.id) byId.set(el.id, el); return el; };

  const form = reg(makeDomNode('form', 'draft-form'));
  const nameIn = reg(makeDomNode('input', 'task-name')); nameIn.value = '测试单';
  const goalIn = reg(makeDomNode('textarea', 'task-goal')); goalIn.value = '完成任务';
  const accIn = reg(makeDomNode('textarea', 'task-acceptance')); accIn.value = '';
  form.elements = { name: nameIn, goal: goalIn, acceptance: accIn };

  const hubConfig = reg(makeDomNode('details', 'formal-team-config-details'));
  const hubSummary = reg(makeDomNode('span', 'formal-default-team-summary'));
  const teamSummaryBar = reg(makeDomNode('div', 'outer-team-summary-bar')); teamSummaryBar.hidden = true;
  const teamSummaryTitle = reg(makeDomNode('strong', 'outer-team-summary-title'));
  const teamSummaryDetail = reg(makeDomNode('small', 'outer-team-summary-detail'));
  const teamFallbackBox = reg(makeDomNode('div', 'outer-team-fallback-box')); teamFallbackBox.hidden = true;
  const useSystemDefaultInput = reg(makeDomNode('input', 'outer-team-use-system-default'));
  const retrySyncBtn = reg(makeDomNode('button', 'outer-team-retry-sync'));
  const teamMode = reg(makeDomNode('input', 'outer-goal-team')); teamMode.checked = true;
  const teamConsent = reg(makeDomNode('input', 'outer-team-consent')); teamConsent.checked = true;
  const consentLabel = reg(makeDomNode('span', 'outer-team-consent-label'));
  consentLabel.textContent = '允许把本单填写的名称、目标和完成标准发送给 Codex 和 Google Antigravity';
  const intakeStatus = reg(makeDomNode('p', 'outer-intake-status'));
  const reviewMode = reg(makeDomNode('select', 'outer-team-review-mode')); reviewMode.value = '';
  const newReqBtn = reg(makeDomNode('button', 'outer-new-request-btn'));
  const refsAnchor = reg(makeDomNode('div', 'outer-local-refs-anchor'));

  const staleGoogleRoles = { implementer: { runtime: 'antigravity-cli', model: 'gemini-4-hydrogen', effort: '' } };
  const storageMap = new Map([['odyssey.team-profile.v1', JSON.stringify(staleGoogleRoles)]]);
  const storage = {
    getItem: k => storageMap.has(k) ? storageMap.get(k) : null,
    setItem: (k, v) => storageMap.set(k, v),
    removeItem: k => storageMap.delete(k),
  };

  globalThis.document = {
    querySelector: sel => sel.startsWith('#') ? (byId.get(sel.slice(1)) || null) : null,
    createElement: tag => makeDomNode(tag),
    createTextNode: text => ({ textContent: text }),
  };
  globalThis.location = { origin: 'http://127.0.0.1:8765', href: 'http://127.0.0.1:8765/#tasks', search: '' };

  try {
    let reqId = null;
    const intake = mountFormalIntake({
      form,
      node: sel => sel.startsWith('#') ? (byId.get(sel.slice(1)) || null) : null,
      canaryRequest: async path => path.endsWith('/inspect_local_refs')
        ? {files:[{name:'synthetic-reference.md', bytes:25, excerpt:'合成参考文本'}]}
        : ({ ticket_id: 'wb-ok' }),
      getRequestId: () => reqId,
      setRequestId: v => { reqId = v; },
      config: FORMAL_CANARY_CONFIG,
      storage,
    });

    assert.equal(hubConfig.open, false);
    assert.match(hubSummary.textContent, /当前默认：已自定义小队/);

    // 中枢配置读取故障独立于当前新单处理模式和摘要。
    teamMode.checked = false;
    intake.sync.state = 'error';
    intake.syncTeamMode();
    assert.equal(hubConfig.open, true);
    assert.match(hubSummary.textContent, /暂未读取本机配置/);
    teamMode.checked = true;

    let syncResult = false;
    intake.sync.state = 'error';
    intake.setEnsureReadyForTest(async () => {
      if (!syncResult) { intake.sync.state = 'error'; return false; }
      intake.sync.state = 'ready';
      return true;
    });

    // 1) 目录失败且未勾选回退：显示回退框并拦截提交
    intake.syncTeamSummary();
    assert.equal(teamFallbackBox.hidden, false);
    assert.match(teamSummaryTitle.textContent, /暂未读取/);
    await assert.rejects(() => intake.buildSubmitBody({ synthetic: false, submitter: {} }), /本单使用系统 Codex 默认分工/);

    // 2) 勾选回退：清空发送许可并切回 Codex
    useSystemDefaultInput.checked = true;
    await useSystemDefaultInput.dispatch('change');
    assert.equal(intake.sync.useSystemDefaultFallback, true);
    assert.equal(teamConsent.checked, false);
    assert.equal(consentLabel.textContent, '允许把本单填写的名称、目标和完成标准发送给 Codex');
    assert.match(teamSummaryTitle.textContent, /系统 Codex 默认分工/);

    // 3) 重新勾选发送许可后按系统 Codex 默认路径构造载荷（不带 team_roles / allow_antigravity_input）
    await assert.rejects(() => intake.buildSubmitBody({ synthetic: false, submitter: {} }), /重新核对资料接收方并勾选发送许可/);
    teamConsent.checked = true;
    const body = await intake.buildSubmitBody({ synthetic: false, submitter: {} });
    assert.equal(body.workflow, 'outer');
    assert.equal(body.allow_model_input, true);
    assert.equal('team_roles' in body, false);
    assert.equal('allow_antigravity_input' in body, false);

    // 4) 有未确认冻结请求时重新同步成功：保留原冻结载荷与接收方
    syncResult = true;
    await retrySyncBtn.dispatch('click');
    assert.deepEqual(intake.getPendingSubmit(), body);
    assert.equal(teamConsent.checked, true);
    assert.equal(consentLabel.textContent, '允许把本单填写的名称、目标和完成标准发送给 Codex');
    assert.match(intakeStatus.textContent, /原分工、接收方与请求编号已保留/);

    intake.openWithClone({ name: '另一单', goal: '不同目标' });
    assert.equal(nameIn.value, '测试单');
    assert.deepEqual(intake.getPendingSubmit(), body);
    const pathInput = refsAnchor.querySelector('#outer-create-ref-path-input');
    pathInput.value = '/synthetic-reference.md';
    await refsAnchor.querySelector('#outer-create-ref-inspect-path').onclick();
    assert.equal(teamConsent.checked, false);
    assert.equal(intake.getPendingSubmit(), null);
    refsAnchor.querySelector('#outer-create-ref-clear').onclick();

    // 5) 放弃未确认请求后重新同步成功：退出回退并要求重确认发送许可
    intake.setPendingSubmitForTest(null);
    await retrySyncBtn.dispatch('click');
    assert.equal(intake.sync.useSystemDefaultFallback, false);
    assert.equal(useSystemDefaultInput.checked, false);
    assert.equal(teamFallbackBox.hidden, true);
    assert.equal(teamConsent.checked, false);
    assert.equal(consentLabel.textContent, '允许把本单填写的名称、目标和完成标准发送给 Codex 和 Google Antigravity');
    assert.equal(newReqBtn.hidden, true);
  } finally {
    globalThis.document = prevDoc;
    globalThis.location = prevLoc;
  }
});

test('formal_intake.js 中枢在配置加载失败后保留统计，可就地重读目录与脏草稿', async () => {
  const previous = {
    document: globalThis.document, location: globalThis.location,
    Option: globalThis.Option, MutationObserver: globalThis.MutationObserver,
  };
  const root = makeDomNode('body');
  const form = makeDomNode('form', 'draft-form');
  const dialog = makeDomNode('dialog', 'task-dialog');
  dialog.append(form);
  form.append(makeDomNode('span', 'outer-team-profile-anchor'), makeDomNode('input', 'outer-goal-team'));
  const panel = makeDomNode('section', 'formal-default-team'); panel.hidden = true;
  const liveAgents = makeDomNode('div', 'live-agents');
  const stats = makeDomNode('div', 'formal-team-stats-anchor');
  const details = makeDomNode('details', 'formal-team-config-details');
  const retry = makeDomNode('button', 'formal-team-config-retry');
  details.append(makeDomNode('span', 'formal-default-team-summary'), retry, makeDomNode('span', 'formal-default-team-anchor'));
  panel.append(stats, details);
  root.append(dialog, panel, liveAgents);
  globalThis.document = {
    querySelector: sel => root.querySelector(sel),
    createElement(tag) {
      const node = makeDomNode(tag);
      if (tag === 'select') Object.defineProperty(node, 'options', { get: () => node.children });
      return node;
    },
  };
  globalThis.location = { origin: 'http://synthetic.invalid' };
  globalThis.Option = class { constructor(label, value) { this.textContent = label; this.value = value; } };
  let dialogChanged;
  globalThis.MutationObserver = class {
    constructor(callback) { dialogChanged = callback; }
    observe() {}
  };
  const attempts = [];
  let directoryGets = 0;
  let directoryUnavailable = true;
  try {
    mountFormalIntake({
      form,
      config: FORMAL_CANARY_CONFIG,
      storage: null,
      importModule: async url => {
        attempts.push(url);
        if (attempts.length === 1) throw Error('合成模块读取失败');
        return import('./frontend/team_defaults.js');
      },
      canaryRequest: async path => {
        if (!path.endsWith('/team-options')) return { window_days: 30, summary: { total_tickets: 1, completed_tickets: 1 } };
        directoryGets += 1;
        if (directoryUnavailable) throw Error('合成目录读取失败');
        return {
          roles: { lead: '负责人' },
          defaults: { runtime: 'codex-app-server', roles: { lead: 'sol' } },
          efforts: {},
          agents: { 'codex-app-server': { label: 'Codex', roles: ['lead'], models: { sol: 'Sol', astra: 'Astra' }, efforts: [] } },
          saved_defaults_configured: true, saved_defaults_version: 2,
        };
      },
    });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(panel.hidden, false);
    assert.equal(liveAgents.hidden, true);
    assert.ok(stats.querySelector('.goal-stats-kpi'));
    assert.equal(details.open, true);
    assert.equal(retry.hidden, false);
    assert.equal(attempts.length, 1);

    await retry.dispatch('click');
    assert.equal(new URL(attempts[1]).searchParams.get('retry'), '1');
    assert.equal(directoryGets, 1);
    assert.equal(retry.hidden, false);
    assert.match(details.collectText(), /暂时无法读取小队选项/);

    directoryUnavailable = false;
    await retry.dispatch('click');
    assert.equal(directoryGets, 2);
    assert.equal(retry.hidden, true);
    const editor = details.querySelector('.team-profile-options');
    assert.equal(editor.tagName, 'SECTION');
    const model = editor.querySelectorAll('select')[1];
    details.open = false;
    model.value = 'astra';
    await model.dispatch('input');
    assert.equal(details.open, true);
    assert.match(details.collectText(), /有未保存修改/);

    directoryUnavailable = true;
    dialog.open = true;
    dialogChanged();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(directoryGets, 3);
    assert.equal(retry.hidden, false);
    directoryUnavailable = false;
    await retry.dispatch('click');
    assert.equal(directoryGets, 4);
    assert.equal(retry.hidden, true);
    assert.equal(editor.querySelectorAll('select')[1].value, 'astra');
    assert.equal(details.open, true);
  } finally {
    Object.assign(globalThis, previous);
  }
});

test('home_queue.js 延迟加载 callHistory 失败重试、搜索清空、导航取消与模块重试恢复', async () => {
  // 1) createLazyCallHistory 首载失败后点重试恢复
  const prevDoc = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    let attempts = 0;
    const refreshes = [];
    const placeholder = makeDomNode('div');
    const panel = createLazyCallHistory(placeholder, () => {}, async () => {
      attempts += 1;
      if (attempts === 1) throw Error('temporary 503');
      return {
        callHistory() {
          return { select() {}, async refresh(id, current) { refreshes.push({ id, ok: current() }); } };
        },
      };
    });
    await panel.refresh('wb-retry-1', () => true);
    assert.equal(attempts, 1);
    assert.ok(placeholder.next);
    const retryBtn = placeholder.next.children.find(c => c.tagName === 'BUTTON');
    const firstBox = placeholder.next;
    await retryBtn.onclick();
    assert.equal(attempts, 2);
    assert.equal(firstBox.removed, true);
    assert.deepEqual(refreshes, [{ id: 'wb-retry-1', ok: true }]);
  } finally {
    globalThis.document = prevDoc;
  }

  // 2) ordinaryHomeList & projectFormalOrdinaryDecisions 保持待办与未知分离
  const task = {
    id: 'wb-existing', name: '合成普通工单', status: 'awaiting_approval', version: 2,
    cards: [
      { id: 1, state: 'open', version: 1, title: '原方案', text: '旧原因' },
      { id: 3, state: 'open', version: 2, title: '等待方案审批', text: '需要确认交付范围' },
    ],
  };
  const rows = projectFormalOrdinaryDecisions([
    task,
    { ...task, id: 'wb-stale', observation_stale: true },
    { ...task, id: 'wb-blocked', status: 'blocked', cards: [], error: '核对本地输入' },
  ], queueFor, (t, c) => t.version === c.version, nextAction);
  assert.deepEqual(rows.map(r => [r.id, r.panel, r.anchor]), [
    ['wb-existing', 'plan', 'approval'],
    ['wb-blocked', 'overview', 'actions'],
  ]);
  assert.deepEqual(ordinaryHomeList([task, { ...task, id: 'wb-delivered', status: 'completed', cards: [] }], rows).map(r => r.id), ['wb-delivered']);
});

test('formal_dom.js 幂等挂载全部正式工作台壳体 DOM 节点并收敛历史导航', async () => {
  const byId = new Map();
  const root = makeDomNode('body');
  const reg = el => { if (el.id) byId.set(el.id, el); return el; };
  const nav = makeDomNode('nav');
  const navTasks = makeDomNode('button', '', 'nav-item'); navTasks.dataset.view = 'tasks';
  const navAgents = makeDomNode('button', '', 'nav-item'); navAgents.dataset.view = 'agents';
  const navApprovals = makeDomNode('button', '', 'nav-item'); navApprovals.dataset.view = 'approvals';
  const navActivity = makeDomNode('button', '', 'nav-item'); navActivity.dataset.view = 'activity';
  const navOverview = makeDomNode('button', '', 'nav-item'); navOverview.dataset.view = 'overview';
  const activation = [];
  for (const button of [navApprovals, navActivity, navOverview]) {
    button.addEventListener('click', () => activation.push(button.dataset.view));
  }
  nav.append(navTasks, navAgents, navApprovals, navActivity, navOverview);
  const subtitle = reg(makeDomNode('p', 'page-subtitle'));
  const liveTasks = reg(makeDomNode('div', 'live-tasks'));
  const histApproval = reg(makeDomNode('details', 'historical-approval-panel'));
  const liveAgents = reg(makeDomNode('div', 'live-agents'));
  const form = reg(makeDomNode('form', 'draft-form'));
  const createOpts = makeDomNode('details', '', 'create-options');
  const goalCheck = reg(makeDomNode('input', 'outer-goal-team'));
  const formStatus = reg(makeDomNode('p', 'task-form-status'));
  form.append(createOpts, goalCheck, formStatus);
  root.append(nav, subtitle, liveTasks, histApproval, liveAgents, form);

  const doc = {
    defaultView: { location: { search: '' } },
    createElement: tag => makeDomNode(tag),
    createTextNode: text => ({ textContent: text }),
    getElementById: id => root.querySelector('#' + id),
    querySelector: sel => {
      if (sel === '.nav-item[data-view="tasks"]') return navTasks;
      if (sel === '.nav-item[data-view="agents"]') return navAgents;
      if (sel === '.nav-item[data-view="approvals"]') return navApprovals;
      if (sel === '.nav-item[data-view="activity"]') return navActivity;
      if (sel === '.nav-item[data-view="overview"]') return navOverview;
      return root.querySelector(sel);
    },
  };
  mountFormalShellDom(doc);
  mountFormalShellDom(doc); // 幂等重复调用不重复插入

  for (const id of [
    'nav-team-ledger', 'nav-legacy-archive', 'desk-summary-strip', 'formal-goal-stage', 'formal-home-decisions',
    'desk-order-switch', 'desk-home-search', 'formal-goal-home', 'formal-goal-approvals',
    'formal-default-team', 'formal-team-stats-anchor', 'formal-team-config-details',
    'formal-default-team-summary', 'formal-default-team-anchor', 'formal-team-config-retry',
    'outer-template-bar', 'outer-local-refs-anchor', 'outer-team-summary-bar',
    'outer-team-fallback-box', 'outer-team-use-system-default', 'outer-team-retry-sync',
    'outer-team-options', 'outer-team-profile-anchor', 'outer-team-settings',
    'outer-team-consent', 'outer-intake-status', 'outer-new-request-btn',
  ]) {
    assert.ok(doc.getElementById(id), 'missing mounted node #' + id);
  }
  // 历史三项入口收进可折叠的「历史归档」，主导航不再散落旧页
  const archive = doc.getElementById('nav-legacy-archive');
  assert.ok(archive.children.some(child => child.children?.includes(navApprovals)));
  assert.ok(archive.children.some(child => child.children?.includes(navActivity)));
  assert.ok(archive.children.some(child => child.children?.includes(navOverview)));
  assert.equal(form.dataset.devFixtures, 'off');
  for (const button of [navApprovals, navActivity, navOverview]) await button.dispatch('click');
  assert.deepEqual(activation, ['approvals', 'activity', 'overview']);

  for (const [search, expected] of [
    ['?dev=1', 'on'],
    ['?canary_fixtures=1', 'on'],
    ['?dev=0&canary_fixtures=0', 'off'],
  ]) {
    doc.defaultView.location.search = search;
    mountFormalShellDom(doc);
    assert.equal(form.dataset.devFixtures, expected, search);
  }
  assert.equal(nav.children.filter(el => el.id === archive.id).length, 1);
  assert.equal(archive.open, false);
  // 多 Agent 中枢中，四核与统计锚点排在可折叠的默认分工配置之前
  const hubPanel = doc.getElementById('formal-default-team');
  const statsIdx = hubPanel.children.findIndex(n => n.id === 'formal-team-stats-anchor');
  const cfgIdx = hubPanel.children.findIndex(n => n.id === 'formal-team-config-details');
  assert.ok(statsIdx >= 0 && cfgIdx > statsIdx);
});

test('sse_client.js 支持 SSE 实时快照推送、工单切换与耗时格式化', () => {
  assert.equal(formatElapsedSeconds(0), '00:00');
  assert.equal(formatElapsedSeconds(75), '01:15');
  assert.equal(formatElapsedSeconds(3661), '1:01:01');
  assert.equal(buildStreamUrl('/api/outer/stream', 'wb-123'), '/api/outer/stream?ticket_id=wb-123');

  const instances = [];
  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.listeners = new Map();
      this.closed = false;
      instances.push(this);
    }
    addEventListener(type, fn) { this.listeners.set(type, fn); }
    emit(type, evt) { this.listeners.get(type)?.(evt); }
    close() { this.closed = true; }
  }
  const snapshots = [];
  const client = createOuterStreamClient({
    baseEndpoint: '/api/outer-canary/stream',
    onSnapshot: (data, tid) => snapshots.push({ data, tid }),
    eventSourceCtor: FakeEventSource,
  });
  client.start('wb-abc');
  client.start('wb-abc');
  assert.equal(instances.length, 1);
  assert.equal(instances[0].url, '/api/outer-canary/stream?ticket_id=wb-abc');
  instances[0].emit('open', {});
  assert.equal(client.isConnected(), true);
  instances[0].emit('snapshot', { data: JSON.stringify({ enabled: true, drafts: [{ id: 'wb-abc' }] }) });
  assert.equal(snapshots.length, 1);
  assert.equal(snapshots[0].tid, 'wb-abc');

  client.setTicket('wb-def');
  assert.equal(instances[0].closed, true);
  assert.equal(instances[1].url, '/api/outer-canary/stream?ticket_id=wb-def');
  instances[0].emit('snapshot', { data: JSON.stringify({ enabled: true, drafts: [] }) });
  assert.equal(snapshots.length, 1);
  instances[1].emit('error', {});
  client.setTicket('wb-def');
  assert.equal(instances.length, 2, '相同工单仍按断线退避等待，不能提前重开连接');
  client.stop();
  assert.equal(instances[1].closed, true);
  assert.equal(client.isConnected(), false);
});

test('artifact_diff.js 行级差异计算与原文退回批注格式准确', () => {
  const diff = computeLineDiff('line1\nold line\nline3', 'line1\nnew line\nextra\nline3');
  assert.equal(diff.stats.added, 2);
  assert.equal(diff.stats.removed, 1);
  assert.equal(diff.stats.unchanged, 2);
  assert.equal(formatReturnQuote('brief.md', 12, '  需要修正结论  '), '> [brief.md:L12] 需要修正结论');
  assert.equal(formatReturnQuote('brief.md', 12, '需要修正结论', '第 2 轮 · v3'), '> [第 2 轮 · v3 · brief.md:L12] 需要修正结论');

  const entries = diffFileEntries(
    { files: { 'a.md': '111', 'old.py': '222', 'img.png': '333' } },
    { files: { 'a.md': '999', 'new.js': '444', 'img.png': '555' } },
  );
  assert.deepEqual(entries.map(e => [e.path, e.status]), [
    ['a.md', 'modified'],
    ['new.js', 'added'],
    ['old.py', 'removed'],
  ]);
});

test('交付浏览只读取有限字节，截断会提示，锁票前保护 Diff', async t => {
  let cancelled = false;
  const encoder = new TextEncoder();
  const response = new Response(new ReadableStream({
    start(controller) { controller.enqueue(encoder.encode('前甲乙后')); },
    cancel() { cancelled = true; },
  }));
  assert.deepEqual(await readArtifactTextPrefix(response, 7), { text: '前甲', truncated: true });
  assert.equal(cancelled, true);
  assert.deepEqual(await readArtifactTextPrefix(new Response('前甲'), 6), { text: '前甲', truncated: false });

  const original = globalThis.document;
  t.after(() => { globalThis.document = original; });
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  const host = makeDomNode();
  const row = { id: 'wb-' + '1'.repeat(32) };
  const versions = [
    { assignment: 'first', sequence: 1, files: { 'brief.md': 'old' } },
    { assignment: 'second', sequence: 2, files: { 'brief.md': 'new' } },
  ];
  const samePrefix = '相同\n'.repeat(600);
  let reads = 0;
  const fetchImpl = async url => {
    reads += 1;
    return new Response(samePrefix + (url.includes('first') ? '旧尾部' : '新尾部'));
  };
  const view = mountArtifactDiffViewer({ container: host, row, versions, config: STANDALONE_CONFIG, fetchImpl });
  await view.renderDiff();
  assert.equal(reads, 2);
  assert.match(view.box.querySelector('p').textContent, /仅对比文件开头/);
  const protectedRow = { ...row, blind_status: 'awaiting_ballot' };
  assert.equal(mountArtifactDiffViewer({ container: host, row: protectedRow, versions, config: STANDALONE_CONFIG, fetchImpl }), null);
  assert.equal(reads, 2);
});

test('ticket_templates.js 与 local_refs.js 覆盖内置模板、再来一单投影与敏感文件过滤', async () => {
  assert.ok(BUILTIN_TEMPLATES.length >= 4);
  const cloned = extractCloneConfig({
    summary: '周报汇总',
    original_request: { name: '周报汇总', goal: '整理本周进度', acceptance: '包含三大块' },
    mandate: {
      team_review_mode: 'review',
      execution_profile: { selections: { lead: { runtime: 'codex-app-server', model: 'gpt-6.2-astra', effort: 'high' } } },
    },
  });
  assert.equal(cloned.goal, '整理本周进度');
  assert.equal(cloned.team_review_mode, 'review');
  assert.equal(cloned.team_roles.lead.model, 'gpt-6.2-astra');

  let savedTemplates = [];
  const store = createTemplateStore({
    config: FORMAL_CANARY_CONFIG,
    request: async (url, body) => {
      if (url === FORMAL_CANARY_CONFIG.templatesEndpoint) return { templates: savedTemplates, version: 1 };
      savedTemplates = body.templates;
      return { ok: true, templates: savedTemplates, version: 2 };
    },
    storage: null,
  });
  await store.addTemplate({ name: '自定义模板', goal: '生成摘要', acceptance: '清晰', team_review_mode: '' });
  assert.equal(store.customList().length, 1);
  await store.removeTemplate(store.customList()[0].id);
  assert.equal(store.customList().length, 0);

  assert.equal(isSensitiveLocalName('.env'), true);
  assert.equal(isSensitiveLocalName('certs/server.pem'), true);
  assert.equal(isSensitiveLocalName('db/tasks.sqlite3'), true);
  assert.equal(isSensitiveLocalName('.git/config'), true);
  assert.equal(isSensitiveLocalName('Library/KEYCHAINS/metadata.txt'), true);
  assert.equal(isSensitiveLocalName('Library/Application Support/AUTOLOOP/run.txt'), true);
  assert.equal(isSensitiveLocalName('docs/plan.md'), false);
  const block = formatLocalRefsBlock([{ name: 'docs/plan.md', bytes: 120, excerpt: '第一版规划' }]);
  assert.match(block, /原件留在本机/);
  assert.match(block, /docs\/plan\.md/);
  assert.equal(extractCloneConfig({original_request:{goal:'新建摘要\n\n' + block}}).goal, '新建摘要');
});

test('模板保存冲突采用当前服务端版本，再次保存保留其他窗口的模板', async () => {
  const other = {id:'other', name:'另一窗口'};
  const store = createTemplateStore({config:FORMAL_CANARY_CONFIG, storage:null, request:async (_url, body) => {
    if (!body) return {templates:[], version:1};
    if (body.expected_version === 1) {
      throw Object.assign(Error('版本冲突'), {status:409, payload:{conflict:true, templates:[other], version:2}});
    }
    assert.equal(body.expected_version, 2);
    assert.deepEqual(body.templates[0], other);
    return {templates:body.templates, version:3};
  }});
  await assert.rejects(store.addTemplate({name:'我的模板', goal:'合成目标'}), /版本冲突/);
  assert.deepEqual(store.customList(), [other]);
  await store.addTemplate({name:'我的模板', goal:'合成目标'});
  assert.equal(store.customList().length, 2);
});

test('已经清空的参考文件不会由迟到的本地预览恢复', async () => {
  const previous = globalThis.document;
  globalThis.document = {createElement: tag => makeDomNode(tag)};
  try {
    let resolvePreview;
    const container = makeDomNode();
    const picker = mountLocalRefPicker({container, config:FORMAL_CANARY_CONFIG, request:() => new Promise(resolve => { resolvePreview = resolve; })});
    container.querySelector('#local-ref-path-input').value = '/synthetic.md';
    const opening = container.querySelector('#local-ref-inspect-path').onclick();
    picker.clear();
    resolvePreview({files:[{name:'synthetic.md', bytes:8, excerpt:'合成文本'}]});
    await opening;
    assert.deepEqual(picker.getSelected(), []);
  } finally {
    globalThis.document = previous;
  }
});

test('ticket_sections.js 结构化澄清点选解析与 Codex PR 集中审计指令生成', () => {
  const opts = parseClarificationOptions([
    'Markdown 导出（推荐）：适合直接阅读',
    { id: 'csv', label: 'CSV 表格', description: '适合导入表格', recommended: false },
    '推荐：纯文本 - 未安装文档工具也可阅读',
  ]);
  assert.equal(opts.length, 3);
  assert.equal(opts[0].recommended, true);
  assert.equal(opts[0].label, 'Markdown 导出');
  assert.equal(opts[0].description, '适合直接阅读');
  assert.equal(opts[1].id, 'csv');
  assert.equal(opts[2].label, '纯文本');
  assert.equal(opts[2].value, '推荐：纯文本 - 未安装文档工具也可阅读');

  const prompt = buildCodexAuditPrompt({
    branch: 'codex/unified-frontend-modules',
    pr_url: 'https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/55',
    authorization: { repo: 'dinggegu-dot/autoloop-outer-intelligence', number: 55, head: 'a'.repeat(40) },
  }, { id: 'wb-' + '1'.repeat(32) });
  assert.match(prompt, /codex\/unified-frontend-modules/);
  assert.match(prompt, /#55/);
  assert.match(prompt, /a{40}/);
  assert.match(prompt, /scripts\/check\.py/);
  const mismatched = buildCodexAuditPrompt({
    pr_url: 'https://github.com/example/other-project/pull/77',
    authorization: { repo: 'example/project', number: 55, head: 'a'.repeat(40) },
  });
  assert.match(mismatched, /github\.com\/example\/project\/pull\/55/);
  assert.doesNotMatch(mismatched, /other-project/);
  assert.equal(buildCodexAuditPrompt({ authorization: { repo: 'example/project', number: 55, head: 'pending' } }), '');
});

test('decision_board.js 渲染本机澄清决策板并采用本轮推荐选项', () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const container = makeDomNode('div');
    const submitted = [];
    const board = {
      board_id: 'board-1234567890ab',
      round_index: 1,
      max_rounds: 2,
      summary_line: '已自动查明 3 项背景 · 1 项按默认推进 · 1 项记入假设账本 · 仅剩 1 个关键决定（已预选推荐项）',
      skeleton_preview: ['后端编排：新增独立模块', '前端界面：统一单壳卡片'],
      auto_resolved_facts: [{ summary: '已读取 AGENTS.md 红线', source: 'AGENTS.md' }],
      auto_defaults: [{ topic: '文案细节', default_decision: '沿用中文规范' }],
      assumption_log: [{ topic: '历史兼容', default_decision: '字段可选' }],
      load_bearing_questions: [
        {
          question_id: 'lb-arch',
          title: '核心实现架构路线',
          why_it_matters: '决定模块边界与后续返工代价',
          recommended_option_id: 'opt-builder',
          anchor_ref: '后端编排',
          contrast_diffs: ['路线差异：增量模块 vs 全量重写'],
          options: [
            { id: 'opt-builder', label: '务实增量路线', description: '低风险快交付', recommended: true },
            { id: 'opt-challenger', label: '插件抽象路线', description: '扩展性更强', recommended: false },
          ],
        },
      ],
      one_click_recommended_payload: { 'lb-arch': 'opt-builder' },
    };
    const dag = {
      estimated_serial_depth: 2,
      packages: [
        { title: '后端模块', write_paths: ['网页工作台/superagent'] },
        { title: '前端模块', write_paths: ['网页工作台/frontend'] },
      ],
    };
    assert.match(formatDecisionBoardSummary(board), /已自动查明 3 项背景/);
    const mounted = mountDecisionBoard({
      container,
      board,
      dag,
      onSubmit: payload => submitted.push(payload),
    });
    assert.ok(mounted);
    assert.deepEqual(mounted.getSelections(), { 'lb-arch': 'opt-builder' });

    const findById = (node, targetId) => {
      if (node.id === targetId) return node;
      for (const child of node.children || []) {
        const hit = findById(child, targetId);
        if (hit) return hit;
      }
      return null;
    };
    const oneClickBtn = findById(mounted.root, 'goal-decision-board-recommended');
    assert.ok(oneClickBtn);
    oneClickBtn.onclick();
    assert.equal(submitted.length, 1);
    assert.equal(submitted[0].use_all_recommended, true);
    assert.equal(submitted[0].board_id, 'board-1234567890ab');
    assert.equal(Object.hasOwn(submitted[0], 'selections'), false);
    assert.equal(STANDALONE_CONFIG.agyStatusEndpoint, '/api/outer/agy-status');
    assert.equal(FORMAL_CANARY_CONFIG.agyStatusEndpoint, '/api/outer-canary/agy-status');
  } finally {
    globalThis.document = previous;
  }
});

function decisionViewHarness(transport, callHistory) {
  const row = { id: 'wb-' + '3'.repeat(32), revision: 2, ticket_team: true, allow_model_input: true,
    status: 'AWAITING_CLARIFICATION', question: { question_id: 'q-current', question_text: '请确认本次交付', options: [] } };
  const drafts = { data: {}, save: values => Object.assign(drafts.data, values) };
  const state = { current: true, consent: null, writes: [] };
  const api = createApiClient({
    getCsrf: () => 'test-csrf',
    fetchImpl: async (url, init) => ({ ok: true, status: 200, json: async () => transport(url, JSON.parse(init.body)) }),
  });
  const renderers = createTicketSectionRenderers({
    config: FORMAL_CANARY_CONFIG, callHistory, call: (name, body) => api.request(outerCommandUrl(FORMAL_CANARY_CONFIG, name), body),
    requiresModelConsent: () => true, canSendText: entry => entry.allow_model_input === true,
    isCurrentBoardView: () => state.current, getDraft: () => drafts, getSection: () => 'outer-history',
    actionStatus: parent => { const text = makeDomNode('p'); parent.append(text); return text; },
    writeButton: (label, id, handler) => { const btn = makeDomNode('button', id); btn.textContent = label; btn.onclick = handler; return btn; },
    askModelInputConsent: (_row, _why, _label, onConfirm) => { state.consent = onConfirm; },
    perform: (...args) => state.writes.push(args),
  });
  const parent = makeDomNode();
  renderers.clarificationForm(row, parent);
  return { row, parent, renderers, state };
}

test('原单决策板用标准 POST 处理两轮，在本人确认接收方后才提交', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const calls = [];
    const { row, parent, state } = decisionViewHarness((url, body) => {
      calls.push({ url, body });
      assert.match(body.board_session, /^[0-9a-f]{32}$/);
      assert.equal(body.board_session, calls[0].body.board_session);
      if (url.endsWith('/decision_board')) {
        assert.deepEqual(Object.keys(body).sort(), ['board_session','revision','round_index','ticket_id']);
        return { board: { board_id: 'b' + body.round_index, ticket_id: row.id, ticket_revision: 2,
          round_index: body.round_index, max_rounds: 2, load_bearing_questions: [] } };
      }
      assert.equal(url, '/api/outer-canary/decision_board_submit');
      assert.equal(body.use_all_recommended, true);
      return body.board_id === 'b1' ? { next_round_index: 2 } : {
        confirmed: { board_id: 'b2', ticket_id: row.id, ticket_revision: 2, formatted_clarification_text: '<b>本机草稿</b>' },
      };
    });
    for (let round = 1; round <= 2; round++) {
      await parent.querySelector('#goal-generate-decision-board').onclick();
      await parent.querySelector('#goal-decision-board-recommended').onclick();
      await new Promise(resolve => setTimeout(resolve, 0));
      assert.equal(state.consent, null);
    }
    assert.equal(calls.length, 4);
    assert.equal(parent.querySelector('b'), null);
    assert.match(parent.collectText(), /<b>本机草稿<\/b>/);
    parent.querySelector('#goal-board-send-answer').onclick();
    assert.equal(state.writes.length, 0);
    state.consent({ allow_model_input: true });
    assert.equal(state.writes.length, 1);
    assert.equal(state.writes[0][1], 'submit');
    assert.deepEqual(state.writes[0][2], { question_id: 'q-current', text: '<b>本机草稿</b>', allow_model_input: true });
    state.current = false;
    state.consent({ allow_model_input: true });
    assert.equal(state.writes.length, 1);
  } finally { globalThis.document = previous; }
});

test('决策板丢弃离开原单后的回执，只在非盲评的授权澄清态显示', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    let finish;
    const { row, parent, renderers, state } = decisionViewHarness(() => new Promise(resolve => { finish = resolve; }));
    const pending = parent.querySelector('#goal-generate-decision-board').onclick();
    await new Promise(resolve => setTimeout(resolve, 0));
    state.current = false;
    finish({ board: { ticket_id: row.id, ticket_revision: 2, round_index: 1, board_id: 'old' } });
    await pending;
    assert.equal(parent.querySelector('#goal-decision-board-recommended'), null);
    assert.equal(state.consent, null);
    for (const restricted of [
      { allow_model_input: false }, { needs_model_consent: true }, { status: 'AUTHORIZED' },
      { question: { ...row.question, answer_status: 'ANSWERED' } },
      { blind_status: 'awaiting_ballot' }, { blind_status: 'locked' },
      { blind_history: [{ status: 'locked' }] },
      { acceptance_contract: { criteria: [{ verifier_id: 'blind-projection' }] } },
    ]) {
      const next = makeDomNode();
      renderers.clarificationForm({ ...row, ...restricted }, next);
      assert.equal(next.querySelector('#goal-generate-decision-board'), null);
    }
  } finally { globalThis.document = previous; }
});

test('原单进度和决定只在当前候选锁票后渲染技术回执', () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    let historyReads = 0;
    const { renderers } = decisionViewHarness(() => {}, () => ({ refresh: () => { historyReads += 1; } }));
    const candidate = { assignment: 'fixture-current', artifact_sha256: 'a'.repeat(64), state: 'pending' };
    const row = {
      journey: { approve: true }, approval_terms: {},
      ticket_team: true, allow_model_input: true,
      execution: {
        plan: {
          execution_route: 'compare', route_reason: '合成路线原因',
          steps: [{ title: '合成执行步骤', execution_route: 'compare' }],
        },
        team_activity: [{ role: 'lead', model: 'fixture-model', status: 'completed' }],
        goal_execution: {
          artifact_reviews: [candidate],
          assignments: [{ id: 'fixture-assignment', run: 61 }],
          decisions: [{ kind: 'run_bound', run: 61 }],
        },
      },
    };
    const reader = makeDomNode();
    renderers.displayProgress(row, reader);
    const box = reader.querySelectorAll('details').find(node => node.dataset.disclosure === 'tech-receipts');
    assert.equal(box.open, false);
    assert.match(box.collectText(), /Router 接单回执/);
    assert.match(box.collectText(), /派工 fixture-assignment/);
    assert.equal(reader.collectText().match(/比较双方案/g)?.length, 2);
    const locked = { status: 'locked', current: true, candidate: candidate.assignment, artifact_sha256: candidate.artifact_sha256 };
    const history = [{ experiment_id: 'fixture-history', candidate: candidate.assignment, status: 'locked' }];
    const completed = { ...row.execution, status: 'completed', goal_delivery: candidate };
    const noCandidate = { ...row.execution, goal_execution: { ...row.execution.goal_execution, artifact_reviews: [] } };
    const cases = [
      [{ blind_status: 'awaiting_ballot' }, false],
      [{ blind_status: 'locked', blind_history: history }, false],
      [{ blind_history: history }, false],
      [{ blind_review: { ...locked, status: 'awaiting_ballot' } }, false],
      [{ blind_review: { ...locked, current: false } }, false],
      [{ blind_review: { ...locked, current: undefined } }, false],
      [{ blind_review: { ...locked, candidate: 'fixture-earlier' } }, false],
      [{ blind_review: { ...locked, artifact_sha256: 'b'.repeat(64) } }, false],
      [{ blind_review: locked, execution: noCandidate }, false],
      [{ blind_review: locked }, true],
      [{ execution: completed, blind_history: history }, false],
      [{ execution: completed, blind_history: history, blind_review: locked }, true],
    ];
    for (const [overlay, visible] of cases) {
      const before = historyReads;
      for (const render of [renderers.displayProgress, renderers.displayDecisions]) {
        const view = makeDomNode();
        render({ ...row, ...overlay }, view);
        const text = view.collectText();
        if (visible) assert.match(text, /fixture-model/);
        else assert.doesNotMatch(text, /技术回执与派工凭据|角色、工具与派工记录|fixture-model|fixture-assignment|Run 61|比较双方案/);
      }
      assert.equal(historyReads - before, visible ? 1 : 0);
    }
    const requiredBlind = { acceptance_contract: { criteria: [{ required: true, verifier_id: 'blind-projection' }] } };
    for (const [overlay, canChange] of [
      [{ execution: noCandidate, ...requiredBlind }, false],
      [{ ...requiredBlind, execution: { ...row.execution, goal_execution: {
        ...row.execution.goal_execution, artifact_reviews: [{ ...candidate, state: 'returned' }],
      } } }, false],
      [{ blind_history: history }, true],
      [{ ...requiredBlind, blind_review: locked }, true],
    ]) {
      const view = makeDomNode();
      renderers.displayDecisions({ ...row, ...overlay }, view);
      assert.equal(Boolean(view.querySelector('#goal-section-revisions')), canChange);
    }
  } finally { globalThis.document = previous; }
});

test('小队统计采用当前时间窗，迟到查询不会改写当前结果', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const calls = new Map();
    const container = makeDomNode();
    mountTeamStatsPanel({ container, config: {}, request: path => new Promise(resolve => calls.set(path, resolve)) });
    const periods = container.querySelectorAll('button').filter(btn => btn.dataset.days);
    assert.deepEqual(periods.map(btn => btn.attributes.get('aria-pressed')), ['false', 'true', 'false']);
    periods[0].onclick();
    assert.deepEqual(periods.map(btn => btn.attributes.get('aria-pressed')), ['true', 'false', 'false']);
    calls.get('/api/outer/team-stats?days=7')({ window_days: 7 });
    await new Promise(resolve => setTimeout(resolve, 0));
    calls.get('/api/outer/team-stats?days=30')({ window_days: 30 });
    await new Promise(resolve => setTimeout(resolve, 0));
    assert.match(container.querySelector('[role=status]').textContent, /近 7 天/);
  } finally { globalThis.document = previous; }
});

test('小队状态把 CLI 文件探测与可在线运行分开', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const container = makeDomNode();
    const config = { agyStatusEndpoint: '/api/outer/agy-status' };
    const panel = mountTeamStatsPanel({
      container, config, request: async path => path === config.agyStatusEndpoint
        ? { agy_cli_detected: true, agy_cli_available: false, live_orchestration_enabled: false }
        : { window_days: 30 },
    });
    await panel.load();
    assert.match(container.collectText(), /已找到 Google Antigravity CLI/);
    assert.match(container.collectText(), /账号和出站隔离待验证/);
    assert.match(container.collectText(), /离线锁定/);
    assert.doesNotMatch(container.collectText(), /适配器可用|已就绪/);
  } finally { globalThis.document = previous; }
});

test('Agent 中枢置顶直接展开四核状态与旁路管家建议，并排在统计看板之前', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const container = makeDomNode();
    const config = {
      agyStatusEndpoint: '/api/outer/agy-status',
      stewardInsightsEndpoint: '/api/outer/steward-insights',
    };
    const panel = mountTeamStatsPanel({
      container,
      config,
      request: async path => {
        if (path === config.agyStatusEndpoint) {
          return {
            agy_cli_detected: false,
            sdk_installed: false,
            agents: [
              { name: '自治评估与拆包 Agent', execution_mode: 'single_shot_preflight', summary: '压缩确认问题与规划工作包。' },
              { name: '独占域执行 Agent', execution_mode: 'horizontal_parallel', summary: '并行推进独立写域工作包。' },
              { name: '影子核验 Agent', execution_mode: 'shadow_concurrent', summary: '同步对照执行证据。' },
              { name: '记忆与证据 Agent', execution_mode: 'async_background', summary: '<em>保留工作记录</em>' },
            ],
          };
        }
        if (path === config.stewardInsightsEndpoint) {
          return { insights: [{ title: '建议切换默认组合', rationale: '近 30 天一次通过率更高。' }] };
        }
        return { window_days: 30, summary: { total_tickets: 2, completed_tickets: 2, first_pass_tickets: 2, first_pass_rate: 1 } };
      },
    });
    await panel.load();
    const root = container.querySelector('#goal-team-stats-panel');
    assert.equal(root.children[0].id, 'goal-agy-hub-panel');
    assert.ok(root.querySelector('.goal-agy-hub'));
    assert.equal(root.querySelectorAll('.goal-agy-card').length, 4);
    assert.equal(root.querySelector('em'), null);
    assert.ok(root.collectText().includes('<em>保留工作记录</em>'));
    assert.match(root.collectText(), /前置单发/);
    assert.match(root.collectText(), /横向并行/);
    assert.match(root.collectText(), /建议切换默认组合/);
  } finally { globalThis.document = previous; }
});

test('统计切换失败时清除旧周期，四核状态和旁路管家继续可读', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const container = makeDomNode();
    const paths = [];
    const config = { agyStatusEndpoint: '/agy-status', stewardInsightsEndpoint: '/steward-insights' };
    const panel = mountTeamStatsPanel({
      container,
      config,
      request: async path => {
        paths.push(path);
        if (path === config.agyStatusEndpoint) return { agy_cli_detected: true };
        if (path === config.stewardInsightsEndpoint) return { insights: [{ title: '整理合成工单', rationale: '便于复盘' }] };
        if (path.endsWith('days=30')) return { window_days: 30, summary: { total_tickets: 2, completed_tickets: 2 } };
        throw new Error('synthetic stats failure');
      },
    });
    await panel.load();
    assert.equal(container.querySelectorAll('.goal-stats-kpi').length, 4);
    const requestCount = paths.length;
    await container.querySelectorAll('button').find(btn => btn.dataset.days === '90').onclick();
    assert.deepEqual(paths.slice(requestCount), ['/api/outer/team-stats?days=90']);
    assert.equal(container.querySelectorAll('.goal-stats-kpi').length, 0);
    assert.match(container.querySelector('[role=status]').textContent, /暂时无法读取近 90 天/);

    await panel.load();
    assert.match(container.collectText(), /离线锁定/);
    assert.match(container.collectText(), /整理合成工单/);
  } finally { globalThis.document = previous; }
});

test('四核和旁路管家各自显示加载结果，刷新时取消旧请求', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const container = makeDomNode();
    const reads = new Map();
    const request = (path, _body, { signal }) => new Promise((resolve, reject) =>
      reads.set(path, { resolve, reject, signal }));
    const panel = mountTeamStatsPanel({
      container, request,
      config: { agyStatusEndpoint: '/agy-status', stewardInsightsEndpoint: '/steward-insights' },
    });
    const staleSteward = reads.get('/steward-insights');
    reads.get('/agy-status').resolve({ agy_cli_detected: true });
    await new Promise(resolve => setImmediate(resolve));
    assert.match(container.collectText(), /离线锁定/);
    assert.match(container.collectText(), /正在读取旁路管家建议/);

    const refreshed = panel.load();
    assert.equal(staleSteward.signal.aborted, true);
    assert.doesNotMatch(container.collectText(), /离线锁定/);
    assert.match(container.collectText(), /正在读取四核编排状态/);
    reads.get('/steward-insights').resolve({ insights: [{ title: '刚返回的建议', rationale: '本次刷新' }] });
    await new Promise(resolve => setImmediate(resolve));
    assert.match(container.collectText(), /刚返回的建议/);
    assert.match(container.collectText(), /正在读取四核编排状态/);
    staleSteward.resolve({ insights: [{ title: '上一轮的旧建议', rationale: '已过时' }] });
    reads.get('/agy-status').reject(new Error('synthetic endpoint failure'));
    reads.get('/api/outer/team-stats?days=30').resolve({ window_days: 30 });
    await refreshed;
    assert.match(container.collectText(), /暂时无法读取四核编排状态/);
    assert.match(container.collectText(), /刚返回的建议/);
    assert.doesNotMatch(container.collectText(), /上一轮的旧建议/);
  } finally { globalThis.document = previous; }
});

test('统计请求超时会取消读取并恢复刷新入口', async context => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  context.mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const container = makeDomNode();
    const signals = [];
    mountTeamStatsPanel({
      container,
      request: (_path, _body, { signal }) => {
        signals.push(signal);
        return new Promise(() => {});
      },
    });
    const refresh = container.querySelectorAll('button').find(btn => btn.textContent === '刷新统计');
    assert.equal(refresh.disabled, true);
    context.mock.timers.tick(15000);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(signals[0].aborted, true);
    assert.equal(refresh.disabled, false);
    assert.match(container.querySelector('[role=status]').textContent, /请刷新重试/);
    const retry = refresh.onclick();
    assert.equal(signals.length, 2);
    context.mock.timers.tick(15000);
    await retry;
  } finally { globalThis.document = previous; }
});

test('WP4：双 CLI 引擎状态条、全 Antigravity 纯 Google 接收方与管家确认操作', async () => {
  const previous = globalThis.document;
  globalThis.document = { createElement: tag => makeDomNode(tag) };
  try {
    const { teamRecipient, teamUsesCodex } = await import('./frontend/team_defaults.js');
    const pureAgy = Object.fromEntries(
      ['intake', 'acceptance', 'coordinator', 'lead', 'advisor', 'design_advisor', 'implementer', 'reviewer']
        .map(r => [r, { runtime: 'antigravity-cli', model: 'gemini-4-neon', effort: 'medium' }]),
    );
    assert.equal(teamUsesCodex(pureAgy), false);
    assert.equal(teamRecipient(pureAgy), 'Google Antigravity');
    assert.equal(teamRecipient({ ...pureAgy, reviewer: { runtime: 'codex-app-server', model: 'gpt-6.2-sol', effort: 'high' } }), 'Codex 和 Google Antigravity');
    assert.equal(teamRecipient(null), 'Codex');

    const container = makeDomNode();
    const calls = [];
    let appliedDefaults = null;
    const config = {
      runtimeStatusEndpoint: '/api/outer/runtime-status',
      stewardInsightsEndpoint: '/api/outer/steward-insights',
      applyStewardInsightEndpoint: '/api/outer/apply_steward_insight',
    };
    const panel = mountTeamStatsPanel({
      container,
      config,
      getDefaultsVersion: () => 3,
      confirmFn: () => true,
      onDefaultsChanged: res => { appliedDefaults = res; },
      request: async (path, body) => {
        calls.push({ path, body });
        if (path === config.runtimeStatusEndpoint) {
          return {
            live_orchestration_enabled: true,
            setup_hint: '双 CLI 平权就绪',
            drivers: {
              'codex-app-server': { label: 'Codex', available: true, installed: true, models: { 'gpt-6.2-sol': 'Sol' } },
              'antigravity-cli': { label: 'Google Antigravity', available: true, installed: true, signed_verified: true, models: { 'gemini-4-neon': 'Neon', 'gemini-4-carbon': 'Carbon' } },
            },
            agents: [{ name: 'Super-Router', execution_mode: 'single_shot_preflight', summary: '拆包' }],
          };
        }
        if (path === config.stewardInsightsEndpoint) {
          return {
            insights: [{
              insight_id: 'route-opt-30d',
              kind: 'routing_optimization',
              title: '建议默认切至全 Antigravity',
              rationale: '通过率更高',
              payload: { recommended_combo: 'Gemini 4 Carbon' },
            }],
            dismissed_count: 0,
          };
        }
        if (path === config.applyStewardInsightEndpoint) {
          return { ok: true, saved_defaults: pureAgy, saved_defaults_version: 4 };
        }
        return { window_days: 30, summary: { total_tickets: 1, completed_tickets: 1 } };
      },
    });
    await panel.load();
    const text = container.collectText();
    assert.match(text, /双 CLI 平权就绪/);
    assert.match(text, /Apple 签名已核验/);
    assert.match(text, /采纳推荐路由/);
    const applyBtn = container.querySelectorAll('button').find(b => b.textContent === '采纳推荐路由');
    await applyBtn.onclick();
    const applyCall = calls.find(c => c.path === config.applyStewardInsightEndpoint);
    assert.equal(applyCall.body.action, 'apply');
    assert.equal(applyCall.body.preset_id, 'all_antigravity');
    assert.equal(applyCall.body.expected_version, 3);
    assert.equal(appliedDefaults.saved_defaults_version, 4);
    assert.match(container.collectText(), /已按建议更新本机默认分工/);

    // steward 绑定 Codex 时 teamUsesCodex 必须返回 true，与后端校验保持一致
    assert.equal(teamUsesCodex({ ...pureAgy, steward: { runtime: 'codex-app-server', model: 'gpt-6.2-sol', effort: 'high' } }), true);
    // app.js 模块顶层必须声明 teamUsesCodex / teamUsesAntigravity（防提交时 ReferenceError）
    const { readFileSync } = await import('node:fs');
    const appSrc = readFileSync(new URL('./app.js', import.meta.url), 'utf8');
    assert.match(appSrc, /^let\b[^\n]*\bteamUsesCodex\b/m);
    assert.match(appSrc, /^let\b[^\n]*\bteamUsesAntigravity\b/m);
  } finally { globalThis.document = previous; }
});
