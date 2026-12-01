"""构建正式工作台的 Codex 团队入口和签名回环服务。"""
import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re
import runpy
import shutil

from prepare_formal_outer_pilot import BOARD, REPO, replace_once, source_only


FRONT_FILES = ("server.py", "index.html", "tasks.js")
HOME_QUEUE_CSS = """
.goal-home .goal-home-header { display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px; }
.goal-home .goal-home-groups { display:grid;gap:14px;grid-template-columns:minmax(0,1fr); }
@media (min-width:740px) {
  .goal-home .goal-home-groups { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
.goal-home .goal-home-list { display:grid;gap:8px;grid-template-columns:repeat(auto-fit,minmax(min(100%,21rem),1fr));list-style:none;margin:0;padding:0;min-width:0; }
.goal-home .goal-home-list h4 { margin:0;font-size:1rem; }
.goal-home .goal-queue { align-content:start;gap:6px; }
.goal-home .goal-empty { border:0;background:transparent;padding:0;font-size:.875rem; }
.goal-home .goal-button { text-decoration:none; }
.goal-home > button { justify-self:start; }
#formal-home-decisions .goal-card { border-inline-start:3px solid var(--goal-primary); }
#formal-home-decisions .goal-chip { background:var(--goal-wait);color:var(--goal-wait-ink); }
#formal-home-decisions .goal-card p { white-space:pre-line; overflow-wrap:anywhere; }
#view-tasks .formal-ordinary-summary {
  display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr));gap:8px;
  grid-auto-flow:row;grid-auto-columns:auto;position:static;max-height:none;overflow:visible;padding:0;
}
#view-tasks .formal-ordinary-summary > button { min-width:0;max-width:none;overflow-wrap:anywhere; }
#view-tasks .formal-ordinary-detail > button { margin-block:0 12px; }
#view-tasks .goal-home { margin-block-end:16px; }
#view-tasks .goal-home .goal-card { min-width:0; overflow-wrap:anywhere; }
#formal-home-decisions .goal-count { background:var(--goal-wait);color:var(--goal-wait-ink); }
#formal-goal-home .goal-flight .goal-count { background:var(--goal-run);color:var(--goal-run-ink); }
#formal-goal-home .goal-card h4 { display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden; }
#draft-form [hidden], #outer-intake-status:empty, #task-form-status:empty,
#draft-form:not(:has(.create-options[open])) #outer-sample-orders { display:none !important; }
#outer-team-settings { margin-block:12px; }
#outer-team-summary-bar {
  display:flex; align-items:center; justify-content:space-between; gap:12px;
  margin-block:12px 10px; padding:11px 14px;
  border:1px solid #d9e4ec; border-radius:12px;
  background:linear-gradient(110deg,#f7fbfd 0%,#fffdf8 100%);
}
#outer-team-summary-bar[hidden] { display:none !important; }
.outer-team-summary-copy { display:grid; gap:3px; min-width:0; }
.outer-team-summary-copy strong { font-size:.875rem; color:#16303d; font-weight:700; line-height:1.35; }
.outer-team-summary-copy small { font-size:.76rem; color:#536977; line-height:1.4; overflow-wrap:anywhere; }
.outer-team-summary-edit {
  flex:none; min-height:36px; padding:5px 11px; border:1px solid #c6d6e0; border-radius:9px;
  background:#fff; color:#225878; font-size:.8rem; font-weight:650; white-space:nowrap;
}
.outer-team-summary-edit:hover { background:#edf4f9; }
#outer-team-fallback-box {
  display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px 12px;
  margin-block:0 10px; padding:10px 14px;
  border:1px solid #e6d4b3; border-radius:12px; background:#fffaf0;
}
#outer-team-fallback-box[hidden] { display:none !important; }
#outer-team-fallback-box .outer-team-check { flex:1 1 240px; padding:2px 0; }
#draft-form label.outer-team-check {
  display:flex; align-items:flex-start; gap:9px; padding:8px 0; margin:0; min-height:40px; font-size:.875rem !important;
}
#draft-form .outer-team-check input { inline-size:1.1rem; block-size:1.1rem; flex:none; margin:2px 0 0; padding:0; accent-color:var(--red); }
#outer-intake-status { color:var(--ux-red); }
"""


def write(path, text):
    if path.suffix == ".py":
        compile(text, path.name, "exec")
    path.write_text(text)


def build_canary_workbench_app(source):
    app = replace_once(source, "const ALLOW_PLAIN_CREATION=true;", "const ALLOW_PLAIN_CREATION=false;")
    app = replace_once(app, "request,renewSession,initial:outer,callHistory,",
                       "request,renewSession,initial:outer,callHistory,formalModelInputConsent:true,")
    return app.replace("'/api/tasks", "'/api/outer-canary/tasks").replace(
        "'/api/outer'", "'/api/outer-canary/drafts'"
    ).replace("'/api/outer/", "'/api/outer-canary/")


def frontend(formal, front):
    server = (formal / "server.py").read_text()
    server = replace_once(server, "import research_library", """from importlib.util import module_from_spec, spec_from_file_location
import sys

# 加载与侧服务同版的角色目录。其余正式工作台模块仍沿用本机版本。
catalogue_spec = spec_from_file_location('agent_catalog', Path(__file__).resolve().parent / 'outer-canary/agent_catalog.py')
agent_catalog = module_from_spec(catalogue_spec)
sys.modules['agent_catalog'] = agent_catalog
catalogue_spec.loader.exec_module(agent_catalog)
import research_library""")
    server = replace_once(server, "                    result = workbench.create(body)",
                          "                    result = workbench.create(agent_catalog.preserve_implicit_roles(body, workbench.store))")
    server = replace_once(server, "            if path.startswith('/api/afr-handoff/'):", """
            canary = getattr(self.server, 'outer_canary', None)
            if (path == '/api/tasks' and body.get('workflow') == 'outer') or path.startswith('/api/outer-canary/'):
                if canary is None:
                    raise Problem('智能工单灰度尚未启用', 404)
                return canary.post(self, path, body)
            if path.startswith('/api/afr-handoff/'):""".lstrip("\n"))
    server = replace_once(server, "        if route.startswith('/api/afr-handoff/'):", """
        canary = getattr(self.server, 'outer_canary', None)
        if canary is not None:
            from outer_canary import ASSETS, PREFIX
            if route in ASSETS or route.startswith(PREFIX):
                try:
                    return canary.get(self, route)
                except OSError:
                    return self.json_response({'error':'智能工单页面暂不可用'}, 503)
        if route.startswith('/api/afr-handoff/'): """.lstrip("\n").rstrip())
    server = replace_once(server, "    args = parser.parse_args()",
                          "    parser.add_argument('--outer-canary-profile', type=Path)\n    args = parser.parse_args()")
    server = replace_once(server, "        server.task_actions = threading.Lock()", """
        if args.outer_canary_profile:
            from outer_canary import OuterCanary
            try:
                server.outer_canary = OuterCanary(args.outer_canary_profile, ROOT / 'outer-canary')
            except (OSError, ValueError, KeyError, TypeError):
                print('智能工单灰度配置无效，已关闭灰度入口', flush=True)
        server.task_actions = threading.Lock()""".lstrip("\n"))
    server = replace_once(server, "        self.respond(file.read_bytes(), types[file.suffix])", """
        body = file.read_bytes()
        if route in ('/', '/index.html') and not getattr(self.server, 'outer_canary', None):
            for region in (b'OUTER-CANARY', b'OUTER-TEAM-OPTIONS', b'OUTER-INTAKE-ADVANCED', b'OUTER-HOME-ASSETS', b'OUTER-HOME-ROUTE', b'OUTER-HOME-QUEUE', b'OUTER-HOME-APPROVALS', b'OUTER-SIDEBAR-LEDGER', b'OUTER-HOME-SUMMARY', b'OUTER-TEAM-SUMMARY'):
                body = body.replace(b'<!--' + region + b'-BEGIN-->', b'<template>', 1)
                body = body.replace(b'<!--' + region + b'-END-->', b'</template>', 1)
        self.respond(body, types[file.suffix])""".lstrip("\n"))
    server = replace_once(server, "        files['/intake_dialog.js']='intake_dialog.js'",
                          "        files['/intake_dialog.js']='intake_dialog.js'\n"
                          "        files['/outer-canary/task_presentation.js']='outer-canary/task_presentation.js'")
    html = (formal / "index.html").read_text()
    html = replace_once(html, '<script src="app.js" defer></script>',
                        '<!--OUTER-HOME-ROUTE-BEGIN--><script src="/outer-canary/ticket_route.js" defer></script><!--OUTER-HOME-ROUTE-END-->\n'
                        '  <script src="app.js" defer></script>')
    html = replace_once(html, '</head>', '''<!--OUTER-HOME-ASSETS-BEGIN--><link rel="stylesheet" href="/outer-canary/goal_team.css"><!--OUTER-HOME-ASSETS-END-->
</head>''')
    html = replace_once(html, '<button class="nav-item active" data-view="tasks" aria-current="page"><span class="nav-icon">⚑</span> 工单工作台 <span class="nav-count">—</span></button>',
                        '''<button class="nav-item active" data-view="tasks" aria-current="page"><span class="nav-icon">⚑</span> 工单工作台 <span class="nav-count">—</span></button>
      <!--OUTER-SIDEBAR-LEDGER-BEGIN--><button class="nav-item" id="nav-team-ledger" data-team-ledger aria-label="团队工单簿" title="团队工单簿" hidden><span class="nav-icon">☰</span> <span class="nav-ledger-full">团队工单簿</span><span class="nav-ledger-compact">工单簿</span> <span class="nav-count" id="nav-team-count" hidden>—</span></button><!--OUTER-SIDEBAR-LEDGER-END-->''')
    html = replace_once(html, '<p id="page-subtitle">处理待办、跟进执行进度、查看交付成果。</p></div>',
                        '''<p id="page-subtitle">处理待办、跟进执行进度、查看交付成果。</p><!--OUTER-HOME-SUMMARY-BEGIN--><div id="desk-summary-strip" class="desk-summary-strip" aria-label="工单概览" hidden><button type="button" class="desk-stat-pill is-decision" data-summary-action="decision"><span class="desk-stat-dot" aria-hidden="true"></span>待我决定 <strong id="desk-stat-decision">0</strong></button><button type="button" class="desk-stat-pill is-flight" data-summary-action="flight"><span class="desk-stat-dot" aria-hidden="true"></span>团队推进中 <strong id="desk-stat-flight">0</strong></button><button type="button" class="desk-stat-pill is-delivery" data-summary-action="delivery"><span class="desk-stat-dot" aria-hidden="true"></span>团队已交付 <strong id="desk-stat-delivery">0</strong></button></div><!--OUTER-HOME-SUMMARY-END--></div>''')
    html = replace_once(html, '<div id="live-tasks">', '''<!--OUTER-HOME-QUEUE-BEGIN-->
        <section id="formal-goal-stage" class="goal-stage" aria-label="团队工单视图" hidden></section>
        <section id="formal-home-decisions" class="goal-team goal-home" aria-labelledby="formal-home-decisions-title" hidden>
          <div class="goal-queue-title"><h2 id="formal-home-decisions-title" tabindex="-1">待我决定</h2>
            <span class="goal-count" hidden></span>
          </div>
          <p class="goal-connection" id="formal-home-ordinary-status" role="status">正在读取普通工单待办。</p>
          <p class="goal-connection" id="formal-home-codex-status" role="status">正在读取团队工单待办。</p>
          <p class="goal-connection" id="formal-home-team-receipt" role="status"></p>
          <button type="button" class="goal-button" hidden>重新读取团队工单</button>
          <ul class="goal-home-list" hidden></ul>
          <details class="desk-more-decisions" hidden><summary></summary><ul class="goal-home-list"></ul></details>
          <p class="goal-empty" hidden>当前没有需要你决定的工单。</p>
        </section>
        <nav id="desk-order-switch" aria-label="选择工单列表" hidden>
          <div class="desk-switch-pills"><button type="button" data-desk-list="team" aria-pressed="true" aria-controls="formal-goal-home">团队工单</button>
          <button type="button" data-desk-list="ordinary" aria-pressed="false" aria-controls="live-tasks">普通工单</button></div>
          <input type="search" id="desk-home-search" class="desk-home-search" placeholder="筛选标题或工单号…" aria-label="筛选工单标题或工单号">
          <a href="/workbench" id="desk-open-ledger">完整工单簿 <span aria-hidden="true">›</span></a>
        </nav>
        <section id="formal-goal-home" class="goal-team goal-home" aria-labelledby="formal-goal-home-title" hidden>
          <h2 id="formal-goal-home-title" tabindex="-1">团队工单</h2>
          <div class="goal-home-groups"></div>
          <nav class="goal-actions" aria-label="其他团队工单" hidden>
            <a class="goal-button" href="/workbench?station=dock" data-station="dock" hidden>已暂停或取消</a>
            <a class="goal-button" href="/workbench?station=unknown" data-station="unknown" hidden>待核对</a>
          </nav>
        </section>
        <!--OUTER-HOME-QUEUE-END--><div id="live-tasks">''')
    html = replace_once(html, '<details id="historical-approval-panel"', '''<!--OUTER-HOME-APPROVALS-BEGIN-->
        <section id="formal-goal-approvals" class="goal-team goal-home" aria-labelledby="formal-goal-approvals-title" hidden>
          <div class="goal-home-header"><h2 id="formal-goal-approvals-title">团队工单</h2>
            <a class="goal-button" href="/workbench?station=decision">查看待决定的团队工单</a>
          </div>
          <p class="goal-connection" role="status"></p>
        </section>
        <!--OUTER-HOME-APPROVALS-END--><details id="historical-approval-panel"''')
    for old, new in (('>待审批 <span id="game-open"', '>普通工单审批 <span id="game-open"'),
                     ('<button class="nav-item" data-view="approvals">', '<button class="nav-item" data-view="approvals" aria-label="普通工单审批">'),
                     ('</span> 待审批 <span class="nav-count red"',
                      '</span> <span class="nav-approvals-full">普通工单审批</span>'
                      '<span class="nav-approvals-compact">工单审批</span> <span class="nav-count red"'),
                     ('aria-label="查看待审批事项"', 'aria-label="查看普通工单审批"')):
        html = replace_once(html, old, new)
    html = replace_once(html, '<div id="live-agents"></div>', """<section class="panel full-panel" id="formal-default-team" hidden>
  <h2>团队工单默认配置</h2><p class="view-intro">为每个角色选择默认 Agent、模型和推理强度。保存后会同步到本机工作台，新建团队工单与跨浏览器访问都会自动沿用。</p>
  <span id="formal-default-team-anchor" hidden></span>
</section><div id="live-agents"></div>""")
    html = replace_once(html, '以下是 AFR 历史项目的飞书卡片预览；要接续当前任务，请打开工单详情的「跨端接续」。',
                        '要从手机继续处理当前工单，请在工单详情点击「跨端接续」，或直接回复飞书里的原工单卡片。以下是飞书进度卡示意图。')
    html = replace_once(html, 'AFR 历史项目 · 卡片设计预览', '飞书跨端接续 · 卡片示意图')
    catalog = runpy.run_path(str(BOARD / "agent_catalog.py"))
    codex_models = catalog["CODEX_MODELS"]
    default_roles = catalog["DEFAULT_ROLES"]
    for prefix in ("create", "change"):
        for role, default in default_roles.items():
            html = codex_select(html, f"{prefix}-{role}", codex_models, default)
    html = codex_select(html, "reviewer-model", codex_models, "")
    html = replace_once(html, '写下你想得到的结果。默认由 Codex 规划、执行和独立审核，实施前由你确认方案。',
                        '只要写下想得到的结果。需要取舍时，团队会带着方案回来。')
    html = replace_once(html, '描述你想要的结果，以及怎样才算做好。', '例如，帮我做一份适合第一次来访的旅行计划。')
    html = replace_once(html, '<details class="create-options">',
                        '''<!--OUTER-TEAM-SUMMARY-BEGIN--><div id="outer-team-summary-bar" hidden><div class="outer-team-summary-copy"><strong id="outer-team-summary-title">由工单团队处理 · 默认小队（Sol / Astra）</strong><small id="outer-team-summary-detail">简单直接做，复杂再比较 · 负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra</small></div><button type="button" id="outer-team-summary-edit" class="outer-team-summary-edit">调整分工</button></div><div id="outer-team-fallback-box" hidden><label class="outer-team-check"><input type="checkbox" id="outer-team-use-system-default"><span>本单使用系统 Codex 默认分工（负责人/执行者/复核者 Sol，顾问 Astra）</span></label><button type="button" id="outer-team-retry-sync" class="outer-team-summary-edit">重新同步本机默认小队</button></div><!--OUTER-TEAM-SUMMARY-END--><details class="create-options">''')
    html = replace_once(html, '完成标准、名称与执行设置</summary>', '补充要求与执行设置（选填）</summary>')
    html = replace_once(html, '怎样算完成？（选填）', '已经想好的完成标准（选填）')
    dialog = '</span></button></form></dialog>'
    # 插在旧提交按钮后，保留表单的默认回车操作。
    html = replace_once(html, dialog, '''</span></button><!--OUTER-CANARY-BEGIN--><details id="outer-sample-orders" class="model-fields"><summary>合成试单</summary><div class="wb-actions">
<button id="outer-canary-submit" type="submit" formnovalidate class="secondary-button">提交合成索引试单</button>
<button id="outer-team-canary-submit" type="submit" formnovalidate class="secondary-button">提交合成简报试单</button>
</div></details><!--OUTER-CANARY-END--></form></dialog>''')
    html, count = re.subn(r'<div class="wb-actions"><button[^>]* data-role-preset="codex">.*?</div>', '', html, count=1)
    if count != 1:
        raise ValueError("未找到旧的普通工单模型预设")
    html = replace_once(html, '</textarea><fieldset class="model-fields"><legend>角色与模型</legend><label for="create-plan">',
                        '''</textarea><!--OUTER-INTAKE-ADVANCED-BEGIN-->
<label class="outer-team-check"><input type="checkbox" id="outer-goal-team" checked><span>交给工单团队处理</span></label>
<div id="outer-team-options" hidden>
<label for="outer-team-review-mode">方案比较</label>
<select id="outer-team-review-mode">
<option value="">简单直接做，复杂再比较</option>
<option value="review">主动比较双方案，由团队判断</option>
<option value="review_and_decide">分步交付，第 2 步请我定方向</option>
</select>
<p class="draft-warning" id="outer-team-review-hint" hidden>团队分步交付，到第 2 步请你选方向。</p>
<span id="outer-team-profile-anchor" hidden></span>
</div><!--OUTER-INTAKE-ADVANCED-END--><fieldset class="model-fields"><legend>角色与模型</legend><label for="create-plan">''')
    html = replace_once(html, '<p class="draft-warning" id="task-form-status">',
                        '''<!--OUTER-TEAM-OPTIONS-BEGIN--><div id="outer-team-settings" hidden>
<label class="outer-team-check"><input type="checkbox" id="outer-team-consent"><span id="outer-team-consent-label">允许把本单填写的名称、目标和完成标准发送给 Codex</span></label>
</div><p class="draft-warning" id="outer-intake-status" role="status"></p><button type="button" id="outer-new-request-btn" class="secondary-button" hidden>放弃上次未确认请求，发起新登记</button><!--OUTER-TEAM-OPTIONS-END--><p class="draft-warning" id="task-form-status">''')
    tasks = replace_once((formal / "tasks.js").read_text(), """    if (working) return;
    working = true;
    const button = form.querySelector('[type=submit]');""", """    if (working) return;
    const team = Boolean(node('#outer-goal-team')?.checked);
    const synthetic = ['outer-canary-submit','outer-team-canary-submit'].includes(event.submitter?.id);
    if (team || synthetic) {
      const consent = node('#outer-team-consent');
      if (!synthetic && !consent.checked) {
        intakeStatus.textContent = '请先勾选发送许可，再提交团队工单。';
        consent.focus();
        return;
      }
      working = true;
      const mySubmitGen = ++submitGeneration;
      syncPendingSubmitUI();
      intakeStatus.textContent = '正在提交工单…';
      const submitter = event.submitter || form.querySelector('[type=submit]');
      submitter.disabled = true;
      try {
        let body;
        if (synthetic) {
          const fixture = submitter.id === 'outer-team-canary-submit' ? 'goal-team-brief-v1' : 'filename-index-v2';
          body = {workflow:'outer',fixture};
        } else if (pendingTeamSubmit) {
          // 首次提交结果未确认时，重试必须沿用已冻结的完整请求体与原请求编号，防止跨窗口同步默认小队覆盖原单分工。
          body = pendingTeamSubmit;
        } else {
          const submitVersion = formEditVersion;
          const explicitSystemDefault = Boolean(useSystemDefaultFallback && !teamProfile?.isDirty());
          if (!teamProfile?.isDirty() && !explicitSystemDefault) {
            let beforeDigest = 'invalid';
            try { beforeDigest = JSON.stringify(teamProfile ? teamProfile.choices() : savedTeamRoles); } catch {}
            const wasReady = teamDefaultsState === 'ready';
            if (ensureTeamDefaultsReady) await ensureTeamDefaultsReady({refresh:true});
            if (formEditVersion !== submitVersion) {
              throw Error('同步默认小队期间表单内容有变化，已保留草稿，请核对后重新提交。');
            }
            if (teamDefaultsState !== 'ready' && !teamProfile?.isDirty()) {
              syncTeamSummary();
              throw Error('暂未读取到本机默认小队配置，请点击「重新同步本机默认小队」，或勾选「本单使用系统 Codex 默认分工」确认后再提交。');
            }
            const afterDigest = JSON.stringify(teamProfile ? teamProfile.choices() : savedTeamRoles);
            syncConsentRecipient();
            if (!consent.checked) {
              throw Error('已同步本机默认小队，资料接收方已更新，请重新核对并勾选发送许可后再提交。');
            }
            if (wasReady && beforeDigest !== afterDigest) {
              throw Error('本机默认小队已在其他窗口更新，请核对最新分工摘要后再点击提交。');
            }
          } else if (explicitSystemDefault) {
            syncConsentRecipient();
            if (!consent.checked) {
              throw Error('本单已切换为系统 Codex 默认分工，请重新核对资料接收方并勾选发送许可后再提交。');
            }
          }
          if (formEditVersion !== submitVersion) {
            throw Error('表单内容已变更，请核对后重新提交。');
          }
          const name = form.elements.name.value.trim();
          const goal = form.elements.goal.value.trim();
          if (!goal) throw Error('请填写希望完成的目标。');
          const acceptance = form.elements.acceptance.value.trim();
          body = {workflow:'outer',name:name || Array.from(goal).slice(0,80).join(''),goal,acceptance,
                  allow_model_input:true,request_id:requestId ||= crypto.randomUUID()};
          const mode = node('#outer-team-review-mode').value;
          if (mode) body.team_review_mode = mode;
          const choices = explicitSystemDefault ? null : (teamProfile ? teamProfile.choices() : savedTeamRoles);
          if (choices) body.team_roles = choices;
          if (teamUsesGoogle(choices)) body.allow_antigravity_input = true;
          pendingTeamSubmit = JSON.parse(JSON.stringify(body));
          pendingTeamDraft = currentTeamDraft();
        }
        const postEditVersion = formEditVersion;
        const postDialogGen = dialogOpenGen;
        const postNavToken = homeQueue?.navToken?.() ?? null;
        const result = await canaryRequest('/api/tasks', body);
        if (mySubmitGen !== submitGeneration) return;
        const hasTicket = typeof result.ticket_id === 'string' && result.ticket_id.length > 0;
        const hasEvent = typeof result.event_id === 'string' && result.event_id.length > 0;
        if (!hasTicket && !hasEvent) {
          throw Error('登记回执缺少工单或事件编号，已保留原草稿与请求编号，请重试或刷新核对。');
        }
        const navChanged = postNavToken !== null && homeQueue?.navToken?.() !== postNavToken;
        const staleModalOrDraft = formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen;
        const showStaleReceipt = (prefix) => {
          const target = new URL('/workbench', location.origin);
          if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
          else target.searchParams.set('outer_event', result.event_id);
          const ref = result.ticket_id || result.event_id || '';
          const link = document.createElement('a');
          link.href = target.href;
          link.textContent = '查看工单（' + ref + '）';
          intakeStatus.replaceChildren(document.createTextNode(prefix), link);
        };
        if (synthetic) {
          if (staleModalOrDraft || navChanged) {
            if (navChanged) homeQueue?.notifyDeferredResult?.(result);
            if (staleModalOrDraft || node('#task-dialog')?.open) showStaleReceipt('合成试单已登记，当前视图与草稿已保留：');
            return;
          }
          if (!pendingTeamSubmit) node('#task-dialog').close();
          if (homeQueue?.openTeamResult) {
            await homeQueue.openTeamResult(result, {
              expectedToken: postNavToken,
              shouldAbort: () => Boolean(node('#task-dialog')?.open || formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen),
            });
          } else {
            const target = new URL('/workbench', location.origin);
            if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
            else target.searchParams.set('outer_event', result.event_id);
            location.assign(target);
          }
          return;
        }
        if (pendingTeamSubmit?.request_id === body.request_id) {
          requestId = null;
          pendingTeamSubmit = null;
          pendingTeamDraft = null;
        }
        if (staleModalOrDraft) {
          syncPendingSubmitUI();
          if (navChanged) homeQueue?.notifyDeferredResult?.(result);
          showStaleReceipt('上一条工单已登记，当前弹窗与草稿已保留：');
          return;
        }
        useSystemDefaultFallback = false;
        if (useSystemDefaultInput) useSystemDefaultInput.checked = false;
        syncPendingSubmitUI();
        node('#task-dialog').close();
        form.reset();
        syncTeamMode();
        if (navChanged) {
          homeQueue?.notifyDeferredResult?.(result);
          return;
        }
        if (homeQueue?.openTeamResult) {
          await homeQueue.openTeamResult(result, {
            expectedToken: postNavToken,
            shouldAbort: () => Boolean(node('#task-dialog')?.open || formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen),
          });
        } else {
          const target = new URL('/workbench', location.origin);
          if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
          else target.searchParams.set('outer_event', result.event_id);
          location.assign(target);
        }
      } catch (error) {
        if (mySubmitGen === submitGeneration) intakeStatus.textContent = error.message;
      } finally {
        working = false;
        submitter.disabled = false;
        syncPendingSubmitUI();
      }
      return;
    }
    working = true;
    const button = form.querySelector('[type=submit]');""")
    tasks = replace_once(tasks, "from './task_presentation.js';", "from './outer-canary/task_presentation.js';")
    tasks = replace_once(tasks, "  const form = document.querySelector('#draft-form');",
                         """  const form = document.querySelector('#draft-form');
  headings.agents[0]='Agent 小队';
  if (location.hash==='#agents') navigate('agents');
  const defaultRoles=""" + json.dumps(default_roles) + ";")
    tasks, count = re.subn(r"    if\(button\.dataset\.rolePreset\)\{.*?\n    \}\n", "", tasks, count=1, flags=re.S)
    if count != 1:
        raise ValueError("未找到旧的模型预设操作")
    tasks, count = re.subn(r"\+\(Array\.from\(form\.elements\).*?DSH 连接。'\)", "", tasks, count=1)
    if count != 1:
        raise ValueError("未找到旧的模型预设提示")
    tasks = replace_once(tasks, "reviewerForm.elements.model.value='deepseek-dsh';",
                         "reviewerForm.elements.model.value='';")
    tasks = replace_once(tasks, "    for(const role of ['plan','execute','review'])changeForm.elements['model_'+role].value=modelFor(task,role);",
                         """    for(const [role,defaultModel] of Object.entries(defaultRoles)){
      const select=changeForm.elements['model_'+role];
      const current=modelFor(task,role);
      select.value=[...select.options].some(o=>o.value===current)?current:defaultModel;
    }""")
    tasks = replace_once(tasks, "  const modeInput=node('#task-mode'), timeInput=node('#task-budget');",
                         """  const teamMode=node('#outer-goal-team');
  const teamConsent=node('#outer-team-consent');
  const intakeStatus=node('#outer-intake-status');
  const newRequestBtn=node('#outer-new-request-btn');
  const teamModelFields=form.querySelector('fieldset.model-fields');
  const teamSummaryBar=node('#outer-team-summary-bar');
  const teamSummaryTitle=node('#outer-team-summary-title');
  const teamSummaryDetail=node('#outer-team-summary-detail');
  const teamSummaryEdit=node('#outer-team-summary-edit');
  const teamFallbackBox=node('#outer-team-fallback-box');
  const useSystemDefaultInput=node('#outer-team-use-system-default');
  const retrySyncBtn=node('#outer-team-retry-sync');
  const teamProfileKey='odyssey.team-profile.v1';
  let savedTeamRoles=null, savedTeamVersion=null, editorTeamVersion=null, pendingConflictVersion=null, pendingConflictSummary='', teamProfile, defaultTeamControl=null, summarizeTeamFn=null, teamCatalogue=null;
  let teamDefaultsState=node('#outer-team-profile-anchor') ? 'loading' : 'ready';
  let useSystemDefaultFallback=false;
  let ensureTeamDefaultsReady=null, formEditVersion=0, dialogOpenGen=0, submitGeneration=0, pendingTeamSubmit=null, pendingTeamDraft=null;
  const syncPendingSubmitUI=()=>{
    if (newRequestBtn) newRequestBtn.hidden = !pendingTeamSubmit || working;
    for (const id of ['#outer-canary-submit', '#outer-team-canary-submit']) {
      const btn = node(id);
      if (btn) btn.disabled = Boolean(pendingTeamSubmit || working);
    }
  };
  const effectiveTeamChoices=()=>{
    if (useSystemDefaultFallback && !teamProfile?.isDirty()) return null;
    return teamProfile ? teamProfile.choices() : savedTeamRoles;
  };
  const currentTeamDraft=()=>{
    let choicesJson='';
    try { choicesJson=JSON.stringify(effectiveTeamChoices()); } catch { choicesJson='invalid'; }
    return JSON.stringify({
      team:Boolean(teamMode?.checked),
      name:form.elements.name?.value.trim() || '',
      goal:form.elements.goal?.value.trim() || '',
      acceptance:form.elements.acceptance?.value.trim() || '',
      mode:node('#outer-team-review-mode')?.value || '',
      systemDefaultFallback:Boolean(useSystemDefaultFallback && !teamProfile?.isDirty()),
      choicesJson,
    });
  };
  const clearPendingSubmit=(clearStatus=false)=>{
    pendingTeamSubmit=null;
    pendingTeamDraft=null;
    requestId=null;
    if (teamDefaultsState==='ready' && useSystemDefaultFallback) {
      useSystemDefaultFallback=false;
      if (useSystemDefaultInput) useSystemDefaultInput.checked=false;
      if (teamConsent) teamConsent.checked=false;
    }
    syncPendingSubmitUI();
    syncConsentRecipient?.();
    if (clearStatus) intakeStatus.textContent='';
  };
  const clearPendingIfDraftChanged=()=>{
    if (!pendingTeamSubmit) { requestId=null; return; }
    if (currentTeamDraft() !== pendingTeamDraft) clearPendingSubmit(false);
  };
  newRequestBtn?.addEventListener('click',()=>{
    if (working) return;
    submitGeneration+=1;
    clearPendingSubmit(false);
    if (teamDefaultsState==='ready') {
      useSystemDefaultFallback=false;
      if (useSystemDefaultInput) useSystemDefaultInput.checked=false;
    }
    syncConsentRecipient();
    intakeStatus.textContent='已放弃上次未确认请求，下一次提交将按新工单生成新的请求编号。';
  });
  try {
    const saved=JSON.parse(localStorage.getItem(teamProfileKey));
    if (saved && typeof saved==='object' && !Array.isArray(saved)) savedTeamRoles=saved;
  } catch {}
  async function canaryRequest(path, body) {
    const send = async () => {
      if (body !== undefined) {
        if (!csrf) await session();
        const res = await fetch(path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Odyssey-CSRF': csrf },
          body: JSON.stringify(body),
          credentials: 'same-origin',
        });
        return res;
      }
      return fetch(path, { cache: 'no-store', credentials: 'same-origin' });
    };
    let response = await send();
    if (response.status === 403) {
      csrf = null;
      await session();
      response = await send();
    }
    let payload = null;
    let parseFailed = false;
    try { payload = await response.json(); } catch { parseFailed = true; }
    if (!response.ok) {
      const error = Error(payload?.error || '操作未确认，请刷新核对');
      error.status = response.status;
      error.payload = payload;
      throw error;
    }
    const cleanPath = String(path || '').split('?', 1)[0];
    const allowArray = cleanPath === '/api/outer/calls' || cleanPath === '/api/outer-canary/calls';
    if (parseFailed || !payload || typeof payload !== 'object' || (!allowArray && Array.isArray(payload))) {
      throw Error('服务器响应未完整送达，操作结果待核对，已保留原草稿，请重试或刷新核对。');
    }
    return payload;
  }
  const teamUsesGoogle=choices=>Object.values(choices || {}).some(choice=>choice?.runtime==='antigravity-cli');
  const reviewModeSummary={
    '':'简单直接做，复杂再比较',
    review:'主动比较双方案，由团队判断',
    review_and_decide:'分步交付，第 2 步请我定方向',
  };
  const syncTeamSummary=()=>{
    if (!teamSummaryBar || !teamMode) return;
    teamSummaryBar.hidden=false;
    const enabled=Boolean(teamMode.checked);
    const showFallback=enabled && teamDefaultsState==='error' && !teamProfile?.isDirty() && !pendingTeamSubmit;
    if (teamFallbackBox) teamFallbackBox.hidden=!showFallback;
    if (!enabled) {
      teamSummaryTitle.textContent='改为普通单线工单处理';
      teamSummaryDetail.textContent='可在下方「补充要求与执行设置」中重新勾选工单团队，或调整单线角色模型。';
      return;
    }
    if (pendingTeamSubmit) {
      const frozenChoices=pendingTeamSubmit.team_roles ?? null;
      const frozenInfo=summarizeTeamFn ? summarizeTeamFn(frozenChoices, teamCatalogue) : {
        label:frozenChoices ? '已冻结自定义小队' : '系统 Codex 默认分工',
        detail:frozenChoices ? '重试将沿用原冻结分工与原请求编号' : '重试将沿用系统 Codex 默认分工与原请求编号',
      };
      teamSummaryTitle.textContent='待重试未确认工单 · '+frozenInfo.label;
      teamSummaryDetail.textContent=frozenInfo.detail;
      return;
    }
    let choices=savedTeamRoles;
    let invalid=false;
    try { choices=effectiveTeamChoices(); } catch { invalid=true; }
    const mode=node('#outer-team-review-mode')?.value || '';
    const modeText=reviewModeSummary[mode] || reviewModeSummary[''];
    if (invalid) {
      teamSummaryTitle.textContent='由工单团队处理 · 部分小队选项待核对';
      teamSummaryDetail.textContent='请点击「调整分工」为当前不可用的角色重新选择模型。';
      return;
    }
    if (teamDefaultsState==='loading' && !teamProfile?.isDirty()) {
      teamSummaryTitle.textContent='由工单团队处理 · 正在读取本机默认小队…';
      teamSummaryDetail.textContent=modeText+' · 正在同步已保存的分工与可选模型目录。';
      return;
    }
    if (showFallback) {
      if (useSystemDefaultFallback) {
        teamSummaryTitle.textContent='由工单团队处理 · 本单使用系统 Codex 默认分工';
        teamSummaryDetail.textContent=modeText+' · 负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra（本单不沿用未同步的本机自定义默认）';
      } else {
        teamSummaryTitle.textContent='由工单团队处理 · 本机默认小队暂未读取';
        teamSummaryDetail.textContent='请点击下方「重新同步本机默认小队」，或勾选「本单使用系统 Codex 默认分工」后提交。';
      }
      return;
    }
    const info=summarizeTeamFn ? summarizeTeamFn(choices, teamCatalogue) : {
      label:choices ? '已自定义小队' : '默认小队（Sol / Astra）',
      detail:choices ? '已应用已保存的角色分工' : '负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra',
    };
    teamSummaryTitle.textContent='由工单团队处理 · '+info.label;
    teamSummaryDetail.textContent=modeText+' · '+info.detail;
  };
  const syncConsentRecipient=()=>{
    if (!teamConsent) return;
    let choices=pendingTeamSubmit ? (pendingTeamSubmit.team_roles ?? null) : savedTeamRoles;
    if (!pendingTeamSubmit) {
      try { choices=effectiveTeamChoices(); } catch {}
    }
    const google=teamUsesGoogle(choices);
    const recipient=google?'Codex 和 Google Antigravity':'Codex';
    const label=node('#outer-team-consent-label');
    const title='允许把本单填写的名称、目标和完成标准发送给 '+recipient;
    if (label.textContent!==title) {
      teamConsent.checked=false;
      label.textContent=title;
    }
    syncTeamSummary();
  };
  useSystemDefaultInput?.addEventListener('change',()=>{
    useSystemDefaultFallback=Boolean(useSystemDefaultInput.checked);
    if (teamConsent) teamConsent.checked=false;
    formEditVersion+=1;
    clearPendingIfDraftChanged();
    syncConsentRecipient();
    intakeStatus.textContent=useSystemDefaultFallback
      ? '本单已切换为系统 Codex 默认分工，请重新核对资料接收方并勾选发送许可后再提交。'
      : '';
  });
  retrySyncBtn?.addEventListener('click',async()=>{
    if (!ensureTeamDefaultsReady) return;
    retrySyncBtn.disabled=true;
    intakeStatus.textContent='正在重新同步本机默认小队…';
    const wasFallback=useSystemDefaultFallback;
    try {
      const ok=await ensureTeamDefaultsReady({refresh:true});
      if (ok) {
        if (pendingTeamSubmit) {
          syncConsentRecipient();
          intakeStatus.textContent='已同步最新本机默认小队（将用于下一张新工单）；当前未确认请求的原分工、接收方与请求编号已保留。';
        } else {
          useSystemDefaultFallback=false;
          if (useSystemDefaultInput) useSystemDefaultInput.checked=false;
          if (wasFallback && teamConsent) teamConsent.checked=false;
          syncConsentRecipient();
          intakeStatus.textContent=wasFallback
            ? '已重新同步本机默认小队，请重新核对分工摘要与发送许可后再提交。'
            : '已重新同步本机默认小队配置。';
        }
      } else {
        syncTeamSummary();
        intakeStatus.textContent='仍未读取到本机默认小队，可稍后重试，或勾选「本单使用系统 Codex 默认分工」继续建单。';
      }
    } finally {
      retrySyncBtn.disabled=false;
    }
  });
  teamSummaryEdit?.addEventListener('click',async()=>{
    const createOptions=form.querySelector('.create-options');
    if (createOptions) createOptions.open=true;
    if (!teamProfile && ensureTeamDefaultsReady) await ensureTeamDefaultsReady({refresh:true});
    const profileDetails=node('#outer-team-options .team-profile-options');
    if (profileDetails && !profileDetails.hidden) {
      profileDetails.open=true;
      teamProfile?.load();
      profileDetails.scrollIntoView({block:'nearest',behavior:'smooth'});
    } else {
      createOptions?.scrollIntoView({block:'nearest',behavior:'smooth'});
    }
  });
  if (node('#outer-team-profile-anchor')) {
    let teamModule=null, teamModuleInFlight=null, teamModuleAttempt=0;
    const loadTeamModule=()=>{
      if (teamModule) return Promise.resolve(teamModule);
      if (teamModuleInFlight) return teamModuleInFlight;
      const modUrl=new URL('/outer-canary/goal_team.js', location.origin);
      if (teamModuleAttempt > 0) modUrl.searchParams.set('retry', String(teamModuleAttempt));
      teamModuleAttempt += 1;
      teamModuleInFlight = import(modUrl.href).then(({mountTeamProfileControl,summarizeTeamChoices})=>{
        summarizeTeamFn=summarizeTeamChoices;
        let optionsPromise=null;
        const loadOptions=async()=>{
          if (!optionsPromise) {
            optionsPromise=canaryRequest('/api/outer-canary/team-options').then(result=>{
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
              teamCatalogue=normalized;
              teamDefaultsState='ready';
              return normalized;
            }).catch(error=>{
              optionsPromise=null;
              if (!teamCatalogue) teamDefaultsState='error';
              syncTeamSummary();
              throw error;
            });
          }
          return optionsPromise;
        };
        const applyAuthoritativeDefaults=(serverDefaults, rawVer, {mode='get', authoritative=true, source='teamProfile'}={})=>{
          const wasFallback = useSystemDefaultFallback;
          teamDefaultsState='ready';
          if (!pendingTeamSubmit) {
            useSystemDefaultFallback=false;
            if (useSystemDefaultInput) useSystemDefaultInput.checked=false;
            if (wasFallback && teamConsent) teamConsent.checked=false;
          }
          const incomingVer = Number.isInteger(rawVer) && rawVer >= 0 ? rawVer : null;
          if (incomingVer !== null && savedTeamVersion !== null && incomingVer < savedTeamVersion) {
            // 忽略落后于已确认版本的延迟 GET / 保存 / 冲突回执，保留最新分工预览、缓存与发送许可状态。
            if (mode === 'save' || (mode === 'get' && source === 'defaultTeam' && (editorTeamVersion === null || !defaultTeamControl || !defaultTeamControl.isDirty()))) {
              editorTeamVersion=incomingVer;
              pendingConflictVersion=savedTeamVersion;
              pendingConflictSummary=summarizeTeamFn
                ? summarizeTeamFn(savedTeamRoles, teamCatalogue).detail
                : (savedTeamRoles ? '已更新自定义分工' : '系统默认小队');
            } else if (mode === 'conflict') {
              pendingConflictVersion=savedTeamVersion;
              pendingConflictSummary=summarizeTeamFn
                ? summarizeTeamFn(savedTeamRoles, teamCatalogue).detail
                : (savedTeamRoles ? '已更新自定义分工' : '系统默认小队');
            }
            syncConsentRecipient();
            syncTeamSummary();
            return {stale:true, effectiveDefaults:savedTeamRoles, effectiveVersion:savedTeamVersion};
          }
          if (incomingVer !== null) {
            savedTeamVersion=incomingVer;
            if (mode === 'save') {
              editorTeamVersion=incomingVer;
              pendingConflictVersion=null;
              pendingConflictSummary='';
            } else if (mode === 'conflict') {
              pendingConflictVersion=incomingVer;
            } else if (source === 'defaultTeam' && (editorTeamVersion === null || !defaultTeamControl || !defaultTeamControl.isDirty())) {
              editorTeamVersion=incomingVer;
              pendingConflictVersion=null;
              pendingConflictSummary='';
            }
          } else if (mode === 'save') {
            pendingConflictVersion=null;
            pendingConflictSummary='';
          }
          if (authoritative) {
            const nextDefaults=serverDefaults ?? null;
            savedTeamRoles=nextDefaults;
            try {
              if (mode === 'save' || !defaultTeamControl?.isDirty()) {
                if (nextDefaults) localStorage.setItem(teamProfileKey,JSON.stringify(nextDefaults));
                else localStorage.removeItem(teamProfileKey);
              }
            } catch {}
            if ((mode === 'save' || mode === 'conflict') && !pendingTeamSubmit && !teamProfile.isDirty()) {
              teamProfile.apply(nextDefaults);
            }
          }
          if (mode === 'conflict') {
            pendingConflictSummary=summarizeTeamFn
              ? summarizeTeamFn(savedTeamRoles, teamCatalogue).detail
              : (savedTeamRoles ? '已更新自定义分工' : '系统默认小队');
          }
          syncConsentRecipient();
          syncTeamSummary();
          return {stale:false, effectiveDefaults:savedTeamRoles, effectiveVersion:savedTeamVersion};
        };
        const adoptServerDefaults=(options, source='teamProfile')=>{
          if (!options) return;
          const authoritative = options.saved_defaults_configured === true || options.saved_defaults != null;
          applyAuthoritativeDefaults(options.saved_defaults ?? null, options.saved_defaults_version, {mode:'get', authoritative, source});
        };
        teamProfile=mountTeamProfileControl(node('#outer-team-profile-anchor'),loadOptions,{
          initial:savedTeamRoles,
          onLoaded:(options)=>adoptServerDefaults(options, 'teamProfile'),
        });
        const defaultTeam=mountTeamProfileControl(node('#formal-default-team-anchor'),loadOptions,{
          initial:savedTeamRoles,
          onLoaded:(options)=>adoptServerDefaults(options, 'defaultTeam'),
          async onSave(choices) {
            let expectedVersion=editorTeamVersion;
            if (pendingConflictVersion !== null) {
              const promptText =
                '其他窗口已保存新版默认小队（最新已保存：' + (pendingConflictSummary || '已更新') +
                '）。确认以当前界面的未保存修改覆盖这份最新配置吗？' +
                '点「取消」会继续保留当前编辑，可刷新页面查看最新分工。';
              if (typeof confirm !== 'function' || !confirm(promptText)) {
                throw Error('已取消覆盖，您的未保存修改仍保留；可刷新页面同步最新分工。');
              }
              expectedVersion=pendingConflictVersion;
            }
            if (!Number.isInteger(expectedVersion) || expectedVersion < 0) {
              throw Error('尚未读取到本机默认小队版本，请刷新页面后再试。');
            }
            let response;
            try {
              response=await canaryRequest('/api/outer-canary/save_team_defaults',{
                team_roles:choices,
                expected_version:expectedVersion,
              });
            } catch (error) {
              if (error?.status === 409 && error?.payload?.conflict === true) {
                optionsPromise=null;
                applyAuthoritativeDefaults(
                  error.payload.saved_defaults ?? null,
                  error.payload.saved_defaults_version,
                  {mode:'conflict', authoritative:true},
                );
                const latestSummary=pendingConflictSummary || (savedTeamRoles ? '已更新自定义分工' : '系统默认小队');
                throw Error(
                  '默认小队已在其他窗口更新（最新已保存：' + latestSummary +
                  '）。您的未保存修改已保留且原版本已冻结；再次点击「保存默认小队」并在确认框同意后才会覆盖，或刷新页面同步最新分工。'
                );
              }
              throw error;
            }
            optionsPromise=null;
            const saved=response.saved_defaults ?? null;
            const applied=applyAuthoritativeDefaults(saved, response.saved_defaults_version, {mode:'save', authoritative:true});
            if (!pendingTeamSubmit && !applied.stale) requestId=null;
            if (applied.stale) {
              return {
                synced: false,
                message: '本次保存已写入旧版本，但本页已读取到更新的默认小队配置（已保留最新分工预览与缓存）。如需覆盖最新分工，请刷新核对或再次保存确认。',
              };
            }
            return saved ? '已保存到本机工作台，新建团队工单与跨浏览器访问都会默认使用这份分工。'
                         : '已恢复系统默认小队，并同步到本机工作台。';
          },
        });
        defaultTeamControl=defaultTeam;
        defaultTeam.show(true);
        const defaultPanel = node('#formal-default-team');
        const liveAgents = node('#live-agents');
        if (defaultPanel) defaultPanel.hidden = false;
        if (liveAgents) liveAgents.hidden = true;
        const intro = node('#formal-default-team .view-intro');
        if (intro && intro.dataset.defaultText) intro.textContent=intro.dataset.defaultText;
        syncTeamMode();
        teamModule={teamProfile, defaultTeam, resetCache:()=>{optionsPromise=null;}};
        return teamModule;
      }).catch(()=>{
        teamDefaultsState='error';
        syncTeamSummary();
        const defaultPanel = node('#formal-default-team');
        const liveAgents = node('#live-agents');
        if (defaultPanel) defaultPanel.hidden = true;
        if (liveAgents) liveAgents.hidden = false;
        const intro = node('#formal-default-team .view-intro');
        if (intro) {
          if (!intro.dataset.defaultText) intro.dataset.defaultText=intro.textContent;
          intro.textContent='暂时无法打开设置，请点击「调整分工」或重试提交，也可刷新工作台。';
        }
        return null;
      }).finally(()=>{
        teamModuleInFlight=null;
      });
      return teamModuleInFlight;
    };
    ensureTeamDefaultsReady=async({refresh=false}={})=>{
      const loaded = await loadTeamModule();
      if (!loaded) { teamDefaultsState='error'; syncTeamSummary(); return false; }
      if (refresh) loaded.resetCache();
      const opts = refresh ? await loaded.teamProfile.reload() : await loaded.teamProfile.load({force:true});
      if (!opts) { teamDefaultsState='error'; syncTeamSummary(); return false; }
      if (refresh) {
        await loaded.defaultTeam.reload();
      }
      const wasFallback = useSystemDefaultFallback;
      teamDefaultsState='ready';
      if (!pendingTeamSubmit) {
        useSystemDefaultFallback=false;
        if (useSystemDefaultInput) useSystemDefaultInput.checked=false;
        if (wasFallback && teamConsent) teamConsent.checked=false;
      }
      syncConsentRecipient();
      return true;
    };
    const dialogNode = node('#task-dialog');
    if (dialogNode && typeof MutationObserver !== 'undefined') {
      new MutationObserver(()=>{
        if (!dialogNode.open) return;
        dialogOpenGen+=1;
        homeQueue?.cancelPendingNavigation?.();
        syncPendingSubmitUI();
        if (pendingTeamSubmit) {
          intakeStatus.textContent='上次提交结果未确认，已保留原请求编号与内容；勾选发送许可后点「提交工单」将按原请求安全重试，或点击下方按钮放弃原请求。';
          return;
        }
        if (!teamProfile?.isDirty() && !useSystemDefaultFallback) ensureTeamDefaultsReady({refresh:true});
        else syncTeamSummary();
      }).observe(dialogNode, {attributes:true, attributeFilter:['open']});
    }
    ensureTeamDefaultsReady();
  }
  const syncTeamMode=()=>{
    const enabled=Boolean(teamMode?.checked);
    if (!teamMode) return;
    node('#outer-team-settings').hidden=!enabled;
    node('#outer-team-options').hidden=!enabled;
    teamProfile?.show(enabled);
    syncConsentRecipient();
    node('#task-form-status').hidden=enabled;
    form.querySelector('.create-options > .draft-warning:last-child').hidden=enabled;
    node('#outer-team-review-hint').hidden=node('#outer-team-review-mode').value!=='review_and_decide';
    if (!enabled) teamConsent.checked=false;
    teamModelFields.hidden=enabled;
    for (const id of ['task-mode','task-budget']) {
      node('#'+id).hidden=enabled;
      form.querySelector('label[for="'+id+'"]').hidden=enabled;
    }
    const button=form.querySelector('[type=submit]');
    if (!button.dataset.defaultText) button.dataset.defaultText=button.textContent;
    button.textContent=enabled?'提交工单':button.dataset.defaultText;
  };
  teamMode?.addEventListener('change',()=>{intakeStatus.textContent='';clearPendingIfDraftChanged();syncTeamMode();});
  node('#outer-team-review-mode')?.addEventListener('change',()=>{clearPendingIfDraftChanged();syncTeamMode();});
  form.addEventListener('input',(event)=>{
    formEditVersion+=1;
    homeQueue?.cancelPendingNavigation?.();
    if (event.target !== teamConsent) clearPendingIfDraftChanged();
    syncConsentRecipient();
  });
  form.addEventListener('change',(event)=>{
    formEditVersion+=1;
    if (event.target !== teamConsent) clearPendingIfDraftChanged();
  });
  teamConsent?.addEventListener('change',()=>{
    if (teamConsent.checked && intakeStatus.textContent.startsWith('请先勾选')) intakeStatus.textContent='';
  });
  for (const name of ['name','goal','acceptance']) {
    form.elements[name].addEventListener('input',()=>{if(teamConsent)teamConsent.checked=false;});
  }
  node('#task-dialog').addEventListener('close',()=>{
    if (teamConsent) {
      teamConsent.checked=false;
      if (!pendingTeamSubmit) intakeStatus.textContent='';
    }
  });
  form.addEventListener('reset',()=>setTimeout(()=>{
    clearPendingSubmit(false);
    teamProfile?.apply(savedTeamRoles);
    syncTeamMode();
  },0));
  syncTeamMode();
  const modeInput=node('#task-mode'), timeInput=node('#task-budget');""")
    tasks = replace_once(tasks, '<h2>任务审批</h2>', '<h2>普通工单审批</h2>')
    activity_switch = '<div class="wb-actions">${tasks.map(t=>`<button class="secondary-button" data-wb-select="${t.id}">${html(t.name)}</button>`).join(\'\')}</div>'
    tasks = replace_once(tasks, activity_switch, '<details class="journal-switch"><summary>切换工单（${tasks.length}）</summary>' + activity_switch + '</details>')
    tasks = replace_once(tasks, '当前没有新的任务审批。', '当前没有新的普通工单审批。')
    tasks = replace_once(tasks, '<h2>我的工单</h2>', "<h2>${homeQueue?'普通工单':'我的工单'}</h2>")
    tasks = replace_once(tasks, """  function approvals(task) {
    return task.cards.filter(card => card.state === 'open').map(card => {
      const applicable = connected && !task.observation_stale && !task.runs?.some(r=>r.state==='unknown') && !task.revision_pending && !task.paused && card.binding?.approval === task.approval?.id
        && card.binding?.version === task.version;""", """  function canAnswerApproval(task, card) {
    return connected && !task.observation_stale && !task.runs?.some(r=>r.state==='unknown') && !task.revision_pending && !task.paused && card.binding?.approval === task.approval?.id
      && card.binding?.version === task.version;
  }
  function approvals(task) {
    return task.cards.filter(card => card.state === 'open').map(card => {
      const applicable = canAnswerApproval(task, card);""")
    tasks = replace_once(tasks, '<div class="next-action">', '<div class="next-action" id="section-actions" tabindex="-1">')
    tasks = replace_once(tasks, '<form class="mission-section" data-research-follow=',
                         '<form class="mission-section" id="section-research-follow" tabindex="-1" data-research-follow=')
    tasks = replace_once(tasks, '    target.innerHTML=markup;\n    if(keep)target.querySelectorAll', """    const previousQuestion=keep ? target.querySelector('#research-question') : null;
    target.innerHTML=markup;
    const currentQuestion=previousQuestion && target.querySelector('#research-question');
    if(currentQuestion){
      currentQuestion.value=previousQuestion.value;
      currentQuestion.setSelectionRange(previousQuestion.selectionStart,previousQuestion.selectionEnd,previousQuestion.selectionDirection);
    }
    if(keep)target.querySelectorAll""")
    tasks = replace_once(tasks, "    if (!tasks.some(task => task.id === selected)", """    const homepageDecisions = homeQueue && fresh ? projectFormalOrdinaryDecisions(tasks, queueFor, canAnswerApproval, nextAction) : [];
    homeQueue?.setOrdinary(fresh ? homepageDecisions : null);
    if (!tasks.some(task => task.id === selected)""")
    tasks = replace_once(tasks, "    const list=visible.map(task=>", """    const summaryTasks=homeQueue ? homeQueue.filterOrdinary(ordinaryHomeList(visible, homepageDecisions)) : visible;
    const list=summaryTasks.map(task=>""")
    tasks = replace_once(tasks, 'aria-pressed="${task.id===selected}"',
                         'aria-pressed="${task.id===selected&&(!homeQueue||selected===linkedTask)}"')
    tasks = replace_once(tasks, "    const showDetail=current && (queue==='all'||visible.some(t=>t.id===selected));",
                         "    const showDetail=current && (!homeQueue||selected===linkedTask) && (queue==='all'||visible.some(t=>t.id===selected));")
    tasks = replace_once(tasks, '${list?`<div class="wb-grid"><div class="wb-list">${list}</div>${selectedDetail}</div>`',
                         """${homeQueue && showDetail ? `<div class="formal-ordinary-detail" id="section-ordinary-detail" tabindex="-1"><button class="secondary-button" data-close-ordinary>收起工单详情</button>${selectedDetail}</div>` :
      homeQueue && list ? `<div class="wb-list formal-ordinary-summary">${list}</div>` :
      homeQueue && visible.length ? empty(homeQueue.hasSearch?.() ? '没有匹配的普通工单。' : '本组工单均在上方「待我决定」。') :
      list?`<div class="wb-grid"><div class="wb-list">${list}</div>${selectedDetail}</div>`""")
    tasks = replace_once(tasks, "    if(button.hasAttribute('data-reset-focus')){",
                         """    if(button.hasAttribute('data-close-ordinary')){
      const previous = selected;
      clearTaskFocus();
      start();render();
      const action = [...document.querySelectorAll('[data-home-key],[data-wb-select]')]
        .find(item=>!item.closest('[hidden]') &&
          (item.dataset.homeKey==='ordinary:'+previous || item.closest('#live-tasks') && item.dataset.wbSelect===previous));
      (action || node('#live-tasks [data-queue="all"]'))?.focus();
      return;
    }
    if(button.hasAttribute('data-reset-focus')){""")
    tasks = replace_once(tasks, "      if(visible.length&&!visible.some(t=>t.id===selected)){",
                         "      if(!homeQueue&&visible.length&&!visible.some(t=>t.id===selected)){")
    tasks = replace_once(tasks, "    if (button.dataset.wbSelect) {",
                         """    if (button.dataset.wbSelect) {
      homeQueue?.cancelPendingNavigation?.();
      const openingSummary=homeQueue && button.closest('.formal-ordinary-summary');""")
    tasks = replace_once(tasks, "      syncTaskURL();\n      render();\n      return;\n    }\n    const action = button.dataset.wbAnswer",
                         """      syncTaskURL();
      render();
      if(openingSummary)focusSection('ordinary-detail');
      return;
    }
    const action = button.dataset.wbAnswer""")
    tasks = replace_once(tasks, "  start();\n})();", """  const homeQueue = mountFormalGoalQueue(node('#formal-home-decisions'),node('#formal-goal-home'),session,
    openSection,{
      stageRoot: node('#formal-goal-stage'),
      openNewTicket: () => showModal('#task-dialog'),
      canaryRequest,
      onSearchChange: () => { if (state) render(); },
      clearOrdinaryFocus: () => { if (linkedTask) { clearTaskFocus(); if (state) render(); } },
    });
  homeQueue?.initRoute();
  const newParam = new URLSearchParams(location.search).get('new');
  if (newParam !== null) {
    const clean = new URL(location.href);
    clean.searchParams.delete('new');
    history.replaceState(history.state, '', clean);
    showModal('#task-dialog');
    if (newParam === 'plain' && teamMode) {
      teamMode.checked = false;
      syncTeamMode();
    }
  }
  start();
})();""")
    tasks += "\n" + (REPO / "scripts/formal_home_goal_queue.js").read_text()
    for name, text in zip(FRONT_FILES, (server, html, tasks)):
        write(front / name, text)
    shutil.copy2(REPO / "scripts/formal_outer_canary.py", front / "outer_canary.py")
    shutil.copy2(REPO / "scripts/formal_outer_canary_wire.py", front)
    ui = front / "outer-canary"
    ui.mkdir()
    shutil.copy2(REPO / "scripts/formal_ticket_route.js", ui / "ticket_route.js")
    candidate = (BOARD / "index.html").read_text().replace('href="/style.css"', 'href="/outer-canary/style.css"').replace(
        'src="/app.js"', 'src="/outer-canary/app.js"').replace('<form id="new">', '<form id="new" hidden>')
    candidate = replace_once(candidate, '<a id="map-link" href="/">王国地图</a><a href="#tickets">工单簿</a>',
                             '<a id="map-link" href="/#tasks">工单工作台</a><a href="/workbench">工单簿</a>')
    write(ui / "index.html", candidate)
    app = build_canary_workbench_app((BOARD / "app.js").read_text())
    write(ui / "app.js", app)
    outer = (BOARD / "outer.js").read_text().replace("'/api/tasks/", "'/api/outer-canary/tasks/").replace(
        "'/api/outer/'", "'/api/outer-canary/'").replace("'/api/outer'", "'/api/outer-canary/drafts'")
    edits = outer.index("    if(!v.artifact_review && !['PAUSED','STOPPED'].includes(d.status)){")
    controls = outer.index("    if(v.pause)", edits)
    outer = outer[:edits] + outer[controls:]
    signoff = outer.index("        if(v.artifact_review && candidate.state==='pending'){")
    downloads = outer.index("      for(const path of e?.artifacts", signoff)
    outer = outer[:signoff] + "      }\n" + outer[downloads:]
    # 合成试单只有机器验收；已签收和用户自由文本操作不从正式灰度转发。
    begin = outer.index("      const required=Boolean(contract.human_review_requirements?.length);")
    end = outer.index("      },true);", begin)
    outer = outer[:begin] + """      action(spec,'批准本版目标与验收',async()=>{
        if(confirm('批准上列目标、验收、权限与预算并开始执行？')){
          await command('approve');
          notice('本版授权已保存。');
        }
""" + outer[end:]
    outer = replace_once(outer, "...binding,...extra,request_id:crypto.randomUUID()",
                         "...(name==='approve'?binding:{ticket_id:d.id,revision:d.revision}),...extra,request_id:crypto.randomUUID()")
    outer = replace_once(outer, "by('launch').hidden=false;", "by('launch').hidden=true;")
    outer = replace_once(outer, "if(query.has('new')){composer.showModal();", "if(query.has('new')){")
    outer = replace_once(outer, "'发布一个目标，开始第一段航程。'", "'请从工单工作台新建工单。'")
    outer = replace_once(outer, "by('map-link').href=chosen?'/?trip='+encodeURIComponent(chosen):'/';",
                         "by('map-link').href='/#tasks';")
    write(ui / "outer.js", outer)
    team = (BOARD / "goal_team.js").read_text().replace("'/api/tasks/", "'/api/outer-canary/tasks/").replace(
        "'/api/outer/'", "'/api/outer-canary/'").replace("'/api/outer'", "'/api/outer-canary/drafts'")
    write(ui / "goal_team.js", team)
    styles = [(BOARD / "goal_team.css").read_text(), HOME_QUEUE_CSS,
              (REPO / "scripts/formal_odyssey_home.css").read_text(),
              (REPO / "scripts/formal_odyssey_views.css").read_text()]
    write(ui / "goal_team.css", "\n".join(styles))
    style = replace_once((BOARD / "style.css").read_text(),
                         ".mast{gap:.5rem}.mast nav{margin-left:auto}.mast nav a:last-child{display:none}",
                         ".mast{gap:.5rem;flex-wrap:wrap}.mast nav{margin-left:auto;gap:.6rem}"
                         ".mast nav a{display:inline-flex;align-items:center;min-height:44px;padding-inline:.25rem}")
    write(ui / "style.css", style)
    shutil.copy2(BOARD / "task_presentation.js", ui / "task_presentation.js")
    shutil.copy2(BOARD / "agent_catalog.py", ui / "agent_catalog.py")
    for character in ("peach.png", "bowser.png"):
        shutil.copy2(REPO / "scripts/assets/odyssey-team" / character, ui)


def codex_select(html, control_id, models, default):
    options = ['<option value="" disabled selected>请选择模型</option>'] if not default else []
    for value, label in models.items():
        selected = " selected" if value == default else ""
        options.append(f'<option value="{value}"{selected}>{escape(label)}</option>')
    start, rest = html.split(f'<select id="{control_id}"', 1)
    attributes, rest = rest.split(">", 1)
    _, ending = rest.split("</select>", 1)
    return start + f'<select id="{control_id}"{attributes} required>' + "".join(options) + "</select>" + ending


def backend(app):
    shutil.copytree(BOARD, app, ignore=source_only(BOARD))
    server = replace_once((app / "server.py").read_text(), """    def local(self):
        return self.headers.get('Host') in {""", """    def local(self):
        from formal_outer_canary_wire import request_nonce
        key = os.environ.get('AUTOLOOP_CANARY_GATEWAY_KEY', '')
        self.canary_nonce = request_nonce(key, self.command, self.path,
                                          self.headers.get('X-Odyssey-Canary-Gateway', ''))
        if self.canary_nonce is None:
            return False
        return self.headers.get('Host') in {""")
    server = replace_once(server, "        for key, value in headers:", """        from formal_outer_canary_wire import response_proof
        if getattr(self, 'canary_nonce', None):
            proof = response_proof(os.environ['AUTOLOOP_CANARY_GATEWAY_KEY'], self.canary_nonce, status, body)
            self.send_header('X-Odyssey-Canary-Proof', proof)
        for key, value in headers:""")
    server = replace_once(server, "            if dsh:\n                return self.dsh_command", """            from outer_canary import (
                SYNTHETIC_ORDER, TEAM_ORDER, command_uses_model_input, valid_command, valid_custom_order,
            )
            if path == '/api/tasks':
                if body not in (SYNTHETIC_ORDER, TEAM_ORDER) and not valid_custom_order(body):
                    raise Problem('请从工作台确认本单资料范围后登记', 409)
            elif not path.startswith('/api/outer/') or not valid_command(path.removeprefix('/api/outer/'), body):
                raise Problem('灰度后台未开放此操作', 400)
            if dsh:
                return self.dsh_command""")
    server = replace_once(server, "legacy_fixture = bool(provided and body.get('allow_model_input') is not True)",
                          "legacy_fixture = body in (SYNTHETIC_ORDER, TEAM_ORDER)")
    approval = "                return self.json_response(dispatch(workbench.outer(),'web',cmd,body))"
    server = replace_once(server, approval, """                if cmd == 'select' and not workbench.outer().event(body['event_id'], 'owner').get('router_selection'):
                    raise Problem('请从原工单渠道核对已有事件', 409)
                free_text = command_uses_model_input(cmd, body)
                if cmd == 'approve' or free_text:
                    current = workbench.outer().get(body.get('ticket_id'), 'owner')
                    if free_text and current.get('allow_model_input') is not True:
                        raise Problem('当前固定试单只接受预设选项。可另建自定义目标工单。', 409)
                if cmd == 'approve':
                    criteria = (current.get('acceptance_contract') or {}).get('criteria', [])
                    if any(c.get('verifier_id') == 'blind-projection' for c in criteria):
                        raise Problem('盲评需使用独立试验工作台。可在此单调整验收方式。', 409)
                    if current.get('allow_model_input') is not True and (not criteria or any(
                            c.get('verification_type') != 'DETERMINISTIC' for c in criteria)):
                        raise Problem('固定试单只接受确定性验收', 409)
                return self.json_response(dispatch(workbench.outer(),'web',cmd,body))""")
    server = replace_once(server, "    if args.outer_goal_team and (\n", """    # 只有签名网关后的专用灰度进程可用持久 side runtime。
    signed_canary = (args.runtime is not None and args.hub_home is not None
                     and re.fullmatch(r'[a-f0-9]{64}', os.environ.get('AUTOLOOP_CANARY_GATEWAY_KEY', ''))
                     and args.runtime.resolve() == ROOT.parent / 'runtime/workbench'
                     and args.hub_home.resolve() == ROOT.parent / 'runtime/hub'
                     and (ROOT.parent / 'runtime/.goal-pilot').is_file())
    if args.outer_goal_team and (
""")
    server = replace_once(server, """            or Path('/private/tmp') not in args.runtime.resolve().parents
            or not (args.runtime.resolve().parent/'.goal-team-pilot').is_file()""", """            or (not signed_canary and (Path('/private/tmp') not in args.runtime.resolve().parents
                or not (args.runtime.resolve().parent/'.goal-team-pilot').is_file()))
            or (signed_canary and (dsh_token or trial_token))""")
    write(app / "server.py", server)
    workbench = (app / "outer_workbench.py").read_text()
    workbench = replace_once(workbench, "    team_enabled = getattr(workbench, 'outer_goal_team', False)",
                             "    team_enabled = getattr(workbench, 'outer_goal_team', False) and (\n"
                             "        not legacy_fixture or 'team_review_mode' in body or body.get('allow_model_input') is True)")
    write(app / "outer_workbench.py", workbench)
    shutil.copy2(REPO / "scripts/formal_outer_canary_wire.py", app)
    shutil.copy2(REPO / "scripts/formal_outer_canary.py", app / "outer_canary.py")
    verifier = Path("验收样例/目标驱动CSV")
    (app / verifier).mkdir(parents=True)
    for name in ("verifier.py", "input.csv"):
        shutil.copy2(BOARD / verifier / name, app / verifier / name)


def prepare(formal, target):
    if target.exists() or formal == target or formal in target.parents or target in formal.parents:
        raise ValueError("请指定一个独立且尚未创建的输出目录")
    for name in FRONT_FILES:
        if (formal / name).is_symlink() or not (formal / name).is_file():
            raise ValueError(f"正式工作台源码不可用或为链接：{name}")
    front = target / "front"
    front.mkdir(parents=True, mode=0o700)
    frontend(formal, front)
    backend(target / "app")
    (target / "baseline.json").write_text(json.dumps(
        {name: hashlib.sha256((formal / name).read_bytes()).hexdigest() for name in FRONT_FILES}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("formal", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        prepare(args.formal.resolve(strict=True), args.output.resolve())
    except (OSError, ValueError) as error:
        parser.error(str(error))
