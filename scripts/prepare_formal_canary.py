"""构建正式工作台的 Codex 团队入口和签名回环服务。

前端统一复用 网页工作台/frontend/ 下的共享 ES Module，仅通过写入 2 行
entry_config.js 显式选择 FORMAL_CANARY_CONFIG，不再对任何前端 JS/HTML/CSS 做字符串拼接替换。
"""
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
VERBATIM_CANARY_FILES = (
    "app.js",
    "outer.js",
    "goal_team.js",
    "style.css",
    "task_presentation.js",
    "agent_catalog.py",
)
CANARY_ENTRY_CONFIG = """import { FORMAL_CANARY_CONFIG } from './config.js';

export const ENTRY_CONFIG = FORMAL_CANARY_CONFIG;
"""


def write(path, text):
    if path.suffix == ".py":
        compile(text, path.name, "exec")
    path.write_text(text)


def patch_formal_server(source):
    server = replace_once(source, "import research_library", """from importlib.util import module_from_spec, spec_from_file_location
import sys

# 加载与侧服务同版的角色目录。其余正式工作台模块仍沿用本机版本。
catalogue_spec = spec_from_file_location('agent_catalog', Path(__file__).resolve().parent / 'outer-canary/agent_catalog.py')
agent_catalog = module_from_spec(catalogue_spec)
sys.modules['agent_catalog'] = agent_catalog
catalogue_spec.loader.exec_module(agent_catalog)
import research_library""")
    # HTTP 头按字节比较；非 ASCII 值应走正常的鉴权拒绝。
    server = server.replace(
        "hmac.compare_digest(token.value, self.server.session_token)",
        "hmac.compare_digest(token.value.encode(), self.server.session_token.encode())",
    ).replace(
        "hmac.compare_digest(self.headers.get('X-Odyssey-CSRF', ''), self.server.csrf)",
        "hmac.compare_digest(self.headers.get('X-Odyssey-CSRF', '').encode(), self.server.csrf.encode())",
    )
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
            for region in (b'OUTER-HOME-ASSETS', b'OUTER-CANARY', b'OUTER-SAMPLE'):
                body = body.replace(b'<!--' + region + b'-BEGIN-->', b'<template>', 1)
                body = body.replace(b'<!--' + region + b'-END-->', b'</template>', 1)
        self.respond(body, types[file.suffix])""".lstrip("\n"))
    server = replace_once(server, "        files['/intake_dialog.js']='intake_dialog.js'",
                          "        files['/intake_dialog.js']='intake_dialog.js'\n"
                          "        files['/outer-canary/task_presentation.js']='outer-canary/task_presentation.js'")
    return server


def patch_formal_index(source, codex_models, default_roles):
    # 仅保留 3 处最小静态标记位（资源入口、团队开关标记、合成试单按钮）；其余壳体 DOM 由 frontend/formal_dom.js 统一装配。
    html = replace_once(
        source,
        '<script src="app.js" defer></script>',
        '<!--OUTER-HOME-ASSETS-BEGIN--><script src="/outer-canary/ticket_route.js" defer></script>'
        '<link rel="stylesheet" href="/outer-canary/goal_team.css"><!--OUTER-HOME-ASSETS-END-->\n'
        '  <script src="app.js" defer></script>',
    )
    for prefix in ("create", "change"):
        for role, default in default_roles.items():
            html = codex_select(html, f"{prefix}-{role}", codex_models, default)
    html = codex_select(html, "reviewer-model", codex_models, "")
    html = replace_once(
        html,
        '<textarea id="task-acceptance" name="acceptance" rows="2" maxlength="4000"></textarea>',
        '<textarea id="task-acceptance" name="acceptance" rows="2" maxlength="4000"></textarea>'
        '<!--OUTER-CANARY-BEGIN--><label class="outer-team-check">'
        '<input type="checkbox" id="outer-goal-team" checked><span>交给工单团队处理</span>'
        '</label><!--OUTER-CANARY-END-->',
    )
    html = replace_once(
        html,
        '</span></button></form></dialog>',
        '</span></button><!--OUTER-SAMPLE-BEGIN--><details id="outer-sample-orders" class="model-fields">'
        '<summary>合成试单</summary><div class="wb-actions">\n'
        '<button id="outer-canary-submit" type="submit" formnovalidate class="secondary-button">提交合成索引试单</button>\n'
        '<button id="outer-team-canary-submit" type="submit" formnovalidate class="secondary-button">提交合成简报试单</button>\n'
        '</div></details><!--OUTER-SAMPLE-END--></form></dialog>',
    )
    return html


def patch_formal_tasks(source, default_roles):
    # 遗留 tasks.js 仅保留薄回调桥接，所有团队建单、默认小队同步与首页队列逻辑均位于 frontend/formal_bridge.js。
    tasks = replace_once(source, "from './task_presentation.js';", "from './outer-canary/task_presentation.js';")
    tasks = replace_once(
        tasks,
        "(() => {\n  const form = document.querySelector('#draft-form');",
        """(async () => {
  const form = document.querySelector('#draft-form');
  let formal = null, homeQueue = null;
  headings.agents[0]='Agent 小队';
  if (location.hash==='#agents') navigate('agents');
  const defaultRoles=""" + json.dumps(default_roles) + ";",
    )
    tasks, count = re.subn(r"    if\(button\.dataset\.rolePreset\)\{.*?\n    \}\n", "", tasks, count=1, flags=re.S)
    if count != 1:
        raise ValueError("未找到旧的模型预设操作")
    tasks, count = re.subn(r"\+\(Array\.from\(form\.elements\).*?DSH 连接。'\)", "", tasks, count=1)
    if count != 1:
        raise ValueError("未找到旧的模型预设提示")
    tasks = replace_once(tasks, "reviewerForm.elements.model.value='deepseek-dsh';",
                         "reviewerForm.elements.model.value='';")
    tasks = replace_once(
        tasks,
        "    for(const role of ['plan','execute','review'])changeForm.elements['model_'+role].value=modelFor(task,role);",
        """    for(const [role,defaultModel] of Object.entries(defaultRoles)){
      const select=changeForm.elements['model_'+role];
      const current=modelFor(task,role);
      select.value=[...select.options].some(o=>o.value===current)?current:defaultModel;
    }""",
    )
    tasks = replace_once(tasks, "  form.addEventListener('input', () => { requestId = null; });",
                         "  form.addEventListener('input', () => { if (!formal?.hasPendingSubmit()) requestId = null; });")
    tasks = replace_once(
        tasks,
        """    if (working) return;
    working = true;
    const button = form.querySelector('[type=submit]');""",
        """    if (working) return;
    if (formal && await formal.handleSubmit(event)) return;
    if (!formal && (node('#outer-goal-team')?.checked || ['outer-canary-submit','outer-team-canary-submit'].includes(event.submitter?.id))) {
      node('#task-form-status').textContent = '团队工单模块暂未就绪，请稍后重试或刷新页面。';
      return;
    }
    working = true;
    const button = form.querySelector('[type=submit]');""",
    )
    tasks = replace_once(tasks, '<h2>任务审批</h2>', '<h2>普通工单审批</h2>')
    activity_switch = '<div class="wb-actions">${tasks.map(t=>`<button class="secondary-button" data-wb-select="${t.id}">${html(t.name)}</button>`).join(\'\')}</div>'
    tasks = replace_once(tasks, activity_switch, '<details class="journal-switch"><summary>切换工单（${tasks.length}）</summary>' + activity_switch + '</details>')
    tasks = replace_once(tasks, '当前没有新的任务审批。', '当前没有新的普通工单审批。')
    tasks = replace_once(tasks, '<h2>我的工单</h2>', "<h2>${homeQueue?'普通工单':'我的工单'}</h2>")
    tasks = replace_once(
        tasks,
        """  function approvals(task) {
    return task.cards.filter(card => card.state === 'open').map(card => {
      const applicable = connected && !task.observation_stale && !task.runs?.some(r=>r.state==='unknown') && !task.revision_pending && !task.paused && card.binding?.approval === task.approval?.id
        && card.binding?.version === task.version;""",
        """  function canAnswerApproval(task, card) {
    return connected && !task.observation_stale && !task.runs?.some(r=>r.state==='unknown') && !task.revision_pending && !task.paused && card.binding?.approval === task.approval?.id
      && card.binding?.version === task.version;
  }
  function approvals(task) {
    return task.cards.filter(card => card.state === 'open').map(card => {
      const applicable = canAnswerApproval(task, card);""",
    )
    tasks = replace_once(tasks, '<div class="next-action">', '<div class="next-action" id="section-actions" tabindex="-1">')
    tasks = replace_once(tasks, '<form class="mission-section" data-research-follow=',
                         '<form class="mission-section" id="section-research-follow" tabindex="-1" data-research-follow=')
    tasks = replace_once(
        tasks,
        '    target.innerHTML=markup;\n    if(keep)target.querySelectorAll',
        """    const previousQuestion=keep ? target.querySelector('#research-question') : null;
    target.innerHTML=markup;
    const currentQuestion=previousQuestion && target.querySelector('#research-question');
    if(currentQuestion){
      currentQuestion.value=previousQuestion.value;
      currentQuestion.setSelectionRange(previousQuestion.selectionStart,previousQuestion.selectionEnd,previousQuestion.selectionDirection);
    }
    if(keep)target.querySelectorAll""",
    )
    tasks = replace_once(
        tasks,
        "    if (!tasks.some(task => task.id === selected)",
        """    const homepageDecisions = formal && homeQueue && fresh ? formal.projectOrdinaryDecisions(tasks, queueFor, canAnswerApproval, nextAction) : [];
    homeQueue?.setOrdinary(fresh ? homepageDecisions : null);
    if (!tasks.some(task => task.id === selected)""",
    )
    tasks = replace_once(
        tasks,
        "    const list=visible.map(task=>",
        """    const summaryTasks=formal && homeQueue ? homeQueue.filterOrdinary(formal.ordinaryHomeList(visible, homepageDecisions)) : visible;
    const list=summaryTasks.map(task=>""",
    )
    tasks = replace_once(tasks, 'aria-pressed="${task.id===selected}"',
                         'aria-pressed="${task.id===selected&&(!homeQueue||selected===linkedTask)}"')
    tasks = replace_once(
        tasks,
        "    const showDetail=current && (queue==='all'||visible.some(t=>t.id===selected));",
        "    const showDetail=current && (!homeQueue||selected===linkedTask) && (queue==='all'||visible.some(t=>t.id===selected));",
    )
    tasks = replace_once(
        tasks,
        '${list?`<div class="wb-grid"><div class="wb-list">${list}</div>${selectedDetail}</div>`',
        """${homeQueue && showDetail ? `<div class="formal-ordinary-detail" id="section-ordinary-detail" tabindex="-1"><button class="secondary-button" data-close-ordinary>收起工单详情</button>${selectedDetail}</div>` :
      homeQueue && list ? `<div class="wb-list formal-ordinary-summary">${list}</div>` :
      homeQueue && visible.length ? empty(homeQueue.hasSearch?.() ? '没有匹配的普通工单。' : '本组工单均在上方「待我决定」。') :
      list?`<div class="wb-grid"><div class="wb-list">${list}</div>${selectedDetail}</div>`""",
    )
    tasks = replace_once(
        tasks,
        "    if(button.hasAttribute('data-reset-focus')){",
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
    if(button.hasAttribute('data-reset-focus')){""",
    )
    tasks = replace_once(tasks, "      if(visible.length&&!visible.some(t=>t.id===selected)){",
                         "      if(!homeQueue&&visible.length&&!visible.some(t=>t.id===selected)){")
    tasks = replace_once(
        tasks,
        "    if (button.dataset.wbSelect) {",
        """    if (button.dataset.wbSelect) {
      homeQueue?.cancelPendingNavigation?.();
      const openingSummary=homeQueue && button.closest('.formal-ordinary-summary');""",
    )
    tasks = replace_once(
        tasks,
        "      syncTaskURL();\n      render();\n      return;\n    }\n    const action = button.dataset.wbAnswer",
        """      syncTaskURL();
      render();
      if(openingSummary)focusSection('ordinary-detail');
      return;
    }
    const action = button.dataset.wbAnswer""",
    )
    tasks = replace_once(
        tasks,
        "  start();\n})();",
        """  const teamMode = node('#outer-goal-team');
  const requestedRoute = new URL(location.href);
  if (requestedRoute.searchParams.get('new') === 'plain') {
    requestedRoute.searchParams.delete('new');
    history.replaceState(history.state, '', requestedRoute);
    if (teamMode) teamMode.checked = false;
    showModal('#task-dialog');
  }
  start();
  if (!teamMode) return;

  try {
    const { mountFormalWorkbench } = await import('./outer-canary/frontend/formal_bridge.js');
    formal = mountFormalWorkbench({
      form,
      renewSession: session,
      getCsrf: () => csrf,
      setCsrf: value => { csrf = value; },
      getWorking: () => working,
      setWorking: value => { working = value; },
      getRequestId: () => requestId,
      setRequestId: value => { requestId = value; },
      hasState: () => Boolean(state),
      render: () => render(),
      openSection,
      clearTaskFocus,
      getLinkedTask: () => linkedTask,
      showModal,
      navigate,
    });
    if (formal) {
      homeQueue = formal.homeQueue;
      formal.start();
      if (state) render();
      return;
    }
  } catch {
    formal = null;
    homeQueue = null;
  }
  // 桥接模块未能启动时，普通工单仍在线。已切换页面的用户留在当前页。
  const params = requestedRoute.searchParams;
  const deskRoute = !requestedRoute.hash || requestedRoute.hash === '#tasks';
  const isTeamRoute = params.has('goal') || params.has('outer_event') || params.has('station') || params.get('ledger') === '1';
  if (deskRoute && isTeamRoute && location.href === requestedRoute.href) {
    const target = new URL('/workbench', requestedRoute);
    for (const key of ['goal', 'outer_event', 'goal_panel', 'station', 'ledger']) {
      if (params.has(key)) target.searchParams.set(key, params.get(key));
    }
    location.assign(target);
    return;
  }
  const message = document.createElement('p');
  message.setAttribute('role', 'status');
  const ledger = document.createElement('a');
  ledger.href = '/workbench';
  ledger.textContent = '打开独立团队工单簿';
  message.append('团队工单界面暂不可用。', ledger);
  node('#live-tasks')?.before(message);
})();""",
    )
    return tasks


def frontend(formal, front):
    catalog = runpy.run_path(str(BOARD / "agent_catalog.py"))
    codex_models = catalog["CODEX_MODELS"]
    default_roles = catalog["DEFAULT_ROLES"]

    server = patch_formal_server((formal / "server.py").read_text())
    html = patch_formal_index((formal / "index.html").read_text(), codex_models, default_roles)
    tasks = patch_formal_tasks((formal / "tasks.js").read_text(), default_roles)
    for name, text in zip(FRONT_FILES, (server, html, tasks)):
        write(front / name, text)

    shutil.copy2(REPO / "scripts/formal_outer_canary.py", front / "outer_canary.py")
    shutil.copy2(REPO / "scripts/formal_outer_canary_wire.py", front)

    ui = front / "outer-canary"
    ui.mkdir()
    shutil.copy2(REPO / "scripts/formal_ticket_route.js", ui / "ticket_route.js")
    shutil.copy2(BOARD / "workbench_canary.html", ui / "index.html")
    for name in VERBATIM_CANARY_FILES:
        shutil.copy2(BOARD / name, ui / name)

    shutil.copytree(BOARD / "frontend", ui / "frontend")
    write(ui / "frontend/entry_config.js", CANARY_ENTRY_CONFIG)

    styles = [
        (BOARD / "goal_team.css").read_text(),
        (BOARD / "frontend/formal_home.css").read_text(),
        (REPO / "scripts/formal_odyssey_home.css").read_text(),
        (REPO / "scripts/formal_odyssey_views.css").read_text(),
    ]
    write(ui / "goal_team.css", "\n".join(styles))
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
    server = replace_once(server, "legacy_fixture = bool(provided and body.get('allow_model_input') is not True and body.get('allow_antigravity_input') is not True)",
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
                             "        not legacy_fixture or 'team_review_mode' in body or body.get('allow_model_input') is True or body.get('allow_antigravity_input') is True)")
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
