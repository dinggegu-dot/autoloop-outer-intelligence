"""在空目录构建正式工作台副本，加入仓库中已版本化的 V2 试点入口。"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

REPO = Path(__file__).resolve().parents[1]
BOARD = REPO / '网页工作台'
BASE = '0507674'
CONFLICT = re.compile(r'^<<<<<<< FORMAL\n(.*?)^=======\n(.*?)^>>>>>>> PILOT\n', re.M | re.S)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'正式工作台入口已变化，请重新核对：{old.splitlines()[0][:100]}')
    return text.replace(old, new, 1)


def merge(formal, name, scratch):
    base = scratch / name
    base.write_bytes(subprocess.check_output(['git', 'show', f'{BASE}:网页工作台/{name}'], cwd=REPO))
    result = subprocess.run(['git', 'merge-file', '-p', '-L', 'FORMAL', '-L', 'BASE', '-L', 'PILOT',
                             str(formal / name), str(base), str(BOARD / name)],
                            capture_output=True, text=True)
    if not 0 <= result.returncode < 127:
        raise ValueError(result.stderr or f'无法合并 {name}')
    return result.stdout


def resolve_server(match):
    formal, pilot = match.groups()
    if "path in ('/api/library/search'" in formal and "path.startswith('/api/outer/')" in pilot:
        marker = '            workbench = self.server.workbench\n'
        return formal + pilot.replace(marker, '', 1)
    if "action=='research-followup'" in formal and "get('outer')" in pilot:
        return pilot + formal
    if "'/api/library/archives'" in formal and "if route == '/api/outer'" in pilot:
        return pilot[:pilot.index("        if route.startswith('/api/tasks'):")] + formal
    if "files = {'/': 'index.html'" in formal and "'cover.html'" in pilot:
        anchor = '        if route not in files:'
        entries = """        if getattr(self.server, 'afr_panel', None):
            files.update({'/afr':'afr.html', '/afr.js':'afr.js'})
        if getattr(getattr(self.server, 'workbench', None), 'outer_enabled', False):
            files.update({'/workbench':'outer-ui/index.html', '/outer-ui/app.js':'outer-ui/app.js',
                          '/outer-ui/style.css':'outer-ui/style.css', '/outer-ui/outer.js':'outer-ui/outer.js',
                          '/outer-ui/intake_dialog.js':'intake_dialog.js',
                          '/outer-ui/task_presentation.js':'outer-ui/task_presentation.js',
                          '/outer-ui/goal_team.js':'outer-ui/goal_team.js',
                          '/outer-ui/goal_team.css':'outer-ui/goal_team.css'})
            for mod in ('config.js','entry_config.js','api.js','dom_helpers.js','blind_review.js','blind_visibility.js',
                        'degraded_view.js','ticket_projection.js','team_defaults.js','draft_preview.js',
                        'ticket_sections.js','ticket_detail.js','home_queue.js','formal_dom.js',
                        'formal_intake.js','formal_bridge.js','sse_client.js','artifact_diff.js',
                        'ticket_templates.js','local_refs.js','team_stats_panel.js','decision_board.js'):
                files['/outer-ui/frontend/' + mod] = 'outer-ui/frontend/' + mod
            if getattr(self.server.workbench, 'outer_goal_team', False):
                files['/workbench'] = 'index.html'
"""
        return replace_once(formal, anchor, entries + anchor)
    if 'server.research_canvas_vault' in formal and 'outer_enabled=args.outer_intelligence' in pilot:
        anchor = '        server.research_canvas_vault'
        return pilot[:pilot.index('        server.odyssey_assets')] + formal[formal.index(anchor):] + '        server.afr_panel = afr_panel\n'
    raise ValueError('正式工作台服务有待人工合并的冲突')


def resolve_workbench(match):
    formal, pilot = match.groups()
    if "task.get('workflow')=='research'" in formal and 'omit_call_payloads(task)' in pilot:
        return pilot + formal
    raise ValueError('正式工作台数据库代码有待人工合并的冲突')


def source_only(formal):
    root_dirs = {'assets', 'frontend', 'superagent', 'vendor'}
    root_extensions = {'.py', '.js', '.css', '.html'}
    asset_extensions = {'.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif'}
    # 历史快照入口会读取现役中台。隔离副本不携带它或其离线数据。
    excluded = {'legacy_snapshot.py'}

    def ignore(directory, names):
        path = Path(directory)
        relative = path.relative_to(formal)
        ignored = set()
        for name in names:
            entry = path / name
            if name.startswith('.') or name in excluded or entry.is_symlink():
                ignored.add(name)
                continue
            if not relative.parts:
                allowed = name in root_dirs if entry.is_dir() else entry.suffix in root_extensions
            elif relative.parts[0] == 'assets':
                allowed = entry.is_dir() or entry.suffix in asset_extensions
            elif relative.parts == ('frontend',):
                allowed = entry.is_file() and entry.suffix in ('.js', '.css')
            elif relative.parts == ('superagent',) and entry.is_dir():
                allowed = name in ('agy_sdk', 'drivers')
            elif relative.parts == ('vendor',):
                allowed = entry.is_file() and (entry.suffix == '.js' or name == 'THREE-LICENSE.txt')
            else:
                allowed = entry.is_file() and entry.suffix == '.py' and not name.startswith('test_')
            if not allowed:
                ignored.add(name)
        return ignored

    return ignore


def prepare(formal, target):
    formal, target = formal.resolve(strict=True), target.resolve()
    if target.exists() or formal in target.parents or target in formal.parents:
        raise ValueError('请选择与正式工作台独立且尚未创建的目标目录')
    for name in ('server.py', 'workbench.py', 'index.html', 'tasks.js'):
        entry = formal / name
        if entry.is_symlink() or not entry.is_file():
            raise ValueError(f'正式工作台源码缺失或包含链接：{name}')
    with tempfile.TemporaryDirectory() as temp:
        scratch = Path(temp)
        server = CONFLICT.sub(resolve_server, merge(formal, 'server.py', scratch))
        workbench = CONFLICT.sub(resolve_workbench, merge(formal, 'workbench.py', scratch))
        if any('<<<<<<<' in content for content in (server, workbench)):
            raise ValueError('存在未解决的源码合并冲突')
        server = replace_once(server, '        if not file.is_file():',
                              '        file = ROOT / files[route]\n        if not file.is_file():')
        server = replace_once(server, "default=(ROOT/'assets/odyssey' if (ROOT/'assets/odyssey').is_dir() else None)", 'default=None')
        server = replace_once(server, '    args = parser.parse_args()\n',
                              """    args = parser.parse_args()
    if args.port == 8765:
        parser.error('正式源码副本须使用不同于 8765 的端口')
""")
        server = replace_once(server, '    if args.snapshot:\n        if not LEGACY_BOARD:',
                              '''    if not args.outer_intelligence:
        parser.error('正式工作台源码副本是隔离智能工单试点，请启用智能接单')
    if args.outer_intelligence:
        runtime, hub = args.runtime.resolve(), args.hub_home.resolve()
        marker = runtime.parent / '.goal-pilot'
        if (runtime.name != 'workbench' or hub != runtime.parent / 'hub'
                or not marker.is_file() or marker.is_symlink()
                or Path('/private/tmp') not in runtime.parents):
            parser.error('正式工作台副本须使用隔离启动器目录及不同于 8765 的端口')
        args.runtime, args.hub_home = runtime, hub
        args.outer_workbench_entry = True
    if args.snapshot:
        if not LEGACY_BOARD:''')
        html = replace_once((formal / 'index.html').read_text(), '<p class="draft-warning" id="task-form-status">',
                            '<label id="outer-opt-in" hidden><input type="checkbox" name="workflow" value="outer"><span id="outer-opt-in-label">使用智能工单试点</span></label><p class="draft-warning" id="task-form-status" role="status">')
        html = replace_once(html, '<div id="live-tasks">', '<div id="goal-team" hidden></div><div id="live-tasks">')
        html = replace_once(html, '<link rel="stylesheet" href="tasks.css">', '<link rel="stylesheet" href="tasks.css"><link rel="stylesheet" href="/outer-ui/goal_team.css">')
        app = replace_once((formal / 'app.js').read_text(), "const initialView = location.hash.slice(1);",
                           """const originalAnchor = location.hash.slice(1);
if (['mission','decision','scope','criteria','budget','progress','checks','artifacts','revisions','outer-history','timeline'].includes(originalAnchor)) {
  const url = new URL(location.href); url.searchParams.set('goal_panel', originalAnchor);
  url.hash = 'tasks'; history.replaceState(history.state, '', url);
}
const initialView = location.hash.slice(1);""")
        research = replace_once((formal / 'research.js').read_text(),
                                "if (view()==='tasks' && (param('task')||selected)) {",
                                "if (view()==='tasks' && !param('goal') && !param('outer_event') && (param('task')||selected)) {")
        research = replace_once(research, "    if (url.href===location.href) return;",
                                """    if (values.task) for (const key of ['goal','outer_event','goal_panel']) url.searchParams.delete(key);
    if (url.href===location.href) return;""")
        tasks = (formal / 'tasks.js').read_text()
        tasks = replace_once(tasks, "    if(task.workflow==='research')return researchDetail(task);",
                             """    if(task.goal_execution?.outer){
      const href='/workbench?task='+encodeURIComponent(task.id)+'&goal='+encodeURIComponent(task.id);
      return `<article class="wb-detail mission-workspace"><h2>${html(task.name)}</h2><p>${html(task.status_label)}</p><a class="primary-button" href="${href}">查看本工单的授权、执行与交付证据</a></article>`;
    }
    if(task.workflow==='research')return researchDetail(task);""")
        tasks = replace_once(tasks, "      if (state?.capability?.goal_enabled) body.workflow='goal';",
                             """      if(!body.workflow && state?.capability?.goal_enabled && !state.capability.outer_enabled) body.workflow='goal';""")
        tasks = replace_once(tasks, "      const result = await post('/api/tasks', body);",
                             """      if(body.workflow==='outer'&&cachedTeamReview&&!syncTeamReview)
        throw Error('团队审稿设置正在读取。请稍后提交。');
      if(body.workflow==='outer')try{sessionStorage.setItem(requestKey,JSON.stringify({id:requestId,fields:body}));}catch{}
      const result = await post('/api/tasks', body);
      if(result.workflow==='outer' && goalDesk){
        node('#task-dialog').close();form.reset();requestId=null;
        clearTaskFocus();
        goalDesk.register(result);
        return;
      }
      if(result.workflow==='outer'){
        const url=new URL('/workbench',location.origin);
        if(result.ticket_id)url.searchParams.set('goal',result.ticket_id);
        else url.searchParams.set('outer_event',result.event_id);
        location.assign(url);
        return;
      }""")
        tasks = replace_once(tasks, "    body.role_models={plan:body.model_plan,execute:body.model_execute,review:body.model_review};",
                             """    if(body.workflow!=='outer' || !body.team_review_mode)delete body.team_review_mode;
    if(body.workflow==='outer'){
      for(const key of ['model_plan','model_execute','model_review','execution_mode','budget_minutes'])delete body[key];
    } else {
      body.role_models={plan:body.model_plan,execute:body.model_execute,review:body.model_review};""")
        tasks = replace_once(tasks, "    if(body.execution_mode === 'auto')body.budget_minutes=60;",
                             "    if(body.execution_mode === 'auto')body.budget_minutes=60;\n    }")
        legacy_status = """    node('#task-form-status').textContent = capability?.configured
      ? [form.elements.model_plan,form.elements.model_execute,form.elements.model_review].map(select=>modelName(select.value)).join(' → ')+(Array.from(form.elements).some(select=>select.value==='deepseek-dsh')?'。'+(state.catalogue?.dsh?.description||'正在读取 DSH 接入状态。'):'。全链使用 Codex，不依赖 DSH 连接。')
      : '执行入口未就绪，提交的任务会保存在工作台。';"""
        tasks = replace_once(tasks, legacy_status, '')
        tasks = replace_once(tasks, "  const modeInput=node('#task-mode')",
                             """  const outerToggle=node('#outer-opt-in');
  let syncTeamReview, cachedTeamReview='';
  const approvalSettings=form.querySelector('.model-fields');
  const createDescription=node('#task-dialog .dialog-description');
  const syncPilot=()=>{
    const capability=state?.capability;
    const enabled=Boolean(capability?.outer_workbench_entry);
    outerToggle.hidden=!enabled;
    form.elements.workflow.disabled=!enabled;
    const pilot=enabled&&form.elements.workflow.checked;
    syncTeamReview?.(pilot);
    node('#outer-opt-in-label').textContent=goalDesk
      ? (goalEntryEnabled?'目标模式':'目标模式（默认 V2）')
      : '使用智能工单试点';
    form.querySelector('[type=submit]').textContent=pilot&&goalDesk?'登记目标':'提交任务并开始规划 →';
    createDescription.hidden=pilot;
    approvalSettings.hidden=pilot;
    for(const id of ['task-mode','task-budget']){
      node('#'+id).hidden=pilot;
      node('label[for="'+id+'"]').hidden=pilot;
    }
    form.querySelector('.create-options .draft-warning').hidden=pilot;
    if(pilot){
      const status=node('#task-form-status');
      if(!status.dataset.error)status.textContent='先整理目标和验收。你批准后，系统开始执行。';
      return;
    }
""" + legacy_status + """
  };
  form.elements.workflow.addEventListener('change',syncPilot);
  form.addEventListener('reset',()=>setTimeout(syncPilot,0));
  const modeInput=node('#task-mode')""")
        goal_desk = """  let goalDesk, goalDeskLoad, goalEntryEnabled=false;
  if(new URLSearchParams(location.search).has('new'))showModal('#task-dialog');
  async function readGoalDesk(path,body){
    if(body)return post(path,body);
    if(!csrf)await session();
    const res=await fetch(path,{cache:'no-store'});
    if(res.status===403)csrf=null;
    const data=await res.json();
    if(!res.ok)throw Error(data.error||'工单暂不可读取');
    return data;
  }
  function updateGoalDesk(tasks,fresh){
    goalDesk?.setRegular(tasks.map(task=>{
      const group=queueFor(task,task.workflow==='research'?connected:fresh);
      const station=['paused','rejected'].includes(task.status)&&group!=='unknown'?'dock':
        ({attention:'decision',running:'flight',delivered:'delivery',all:'dock'})[group]||'unknown';
      return {...task,station,reason:nextAction(task)};
    }),fresh);
  }
  function startGoalDesk(){
    if(goalDeskLoad)return goalDeskLoad;
    goalDeskLoad=(async()=>{
      const data=await readGoalDesk('/api/outer');
      goalEntryEnabled=Boolean(data.goal_team_enabled);
      if(!data.enabled||(!goalEntryEnabled&&!data.drafts?.some(row=>row.approval_terms?.execution_profile)))return;
      const [{mountGoalTeam,mountTeamReviewControl},{callHistory}]=await Promise.all([import('/outer-ui/goal_team.js'),import('/outer-ui/outer.js')]);
      goalDesk=mountGoalTeam(node('#goal-team'),{
        request:readGoalDesk,initial:data,callHistory,
        regularOpen:(id,anchor)=>openSection(id,anchor==='approval'?'plan':anchor==='artifacts'?'results':'overview',anchor==='progress'?'goal':anchor),
        regularVisibility:visible=>{
          node('#live-tasks').hidden=!visible;
          if(!visible&&linkedTask){linkedTask=null;selected=null;queue='all';panel='overview';artifactVersion=null;start();}
        },
        viewChanged:()=>navigate('tasks'),
      });
      if(goalEntryEnabled)syncTeamReview=mountTeamReviewControl(outerToggle,cachedTeamReview);
      syncPilot();render();
    })().catch(()=>{goalDeskLoad=null;});
    return goalDeskLoad;
  }
"""
        tasks = replace_once(tasks, "  function render() {", goal_desk + "  function render() {\n    syncPilot();")
        tasks = replace_once(tasks, "    const tasks=[...records].sort", "    updateGoalDesk(records,fresh);\n    if(state&&!goalDeskLoad)startGoalDesk();\n    const tasks=[...records].sort")
        tasks = replace_once(tasks, "  function openSection(taskId,targetPanel='overview',anchor){", """  function openSection(taskId,targetPanel='overview',anchor){
    if(goalDesk?.hasTicket(taskId)){goalDesk.open(taskId,anchor||'progress');return;}
    goalDesk?.showRegular(taskId);""")
        tasks = replace_once(tasks, "  form.addEventListener('input', () => { requestId = null; });", """  const requestKey='autoloop-goal-creation';
  try{
    const cached=JSON.parse(sessionStorage.getItem(requestKey));
    if(cached){
      requestId=cached.id;
      for(const name of ['goal','name','acceptance'])form.elements[name].value=cached.fields[name]||'';
      form.elements.workflow.checked=cached.fields.workflow==='outer';
      cachedTeamReview=cached.fields.team_review_mode||'';
    }
  }catch{}
  form.addEventListener('input', () => {
    requestId=null;delete node('#task-form-status').dataset.error;
    try{sessionStorage.removeItem(requestKey);}catch{}
  });""")
        tasks = replace_once(tasks, "      selected = result.task.id;queue='all';panel='overview';artifactVersion=null;syncTaskURL();",
                             "      selected = result.task.id;queue='all';panel='overview';artifactVersion=null;syncTaskURL();goalDesk?.showRegular(selected);")
        tasks = replace_once(tasks, "      if(result.workflow==='outer' && goalDesk){", """      if(result.workflow==='outer')try{sessionStorage.removeItem(requestKey);}catch{}
      if(result.workflow==='outer' && goalDesk){""")
        tasks = replace_once(tasks, "      node('#task-form-status').textContent = error.message;", """      const status=node('#task-form-status');status.dataset.error='true';status.textContent = error.message;""")
        tasks = replace_once(tasks, "  form.addEventListener('reset',()=>setTimeout(syncPilot,0));", """  form.addEventListener('reset',()=>{
    cachedTeamReview='';delete node('#task-form-status').dataset.error;setTimeout(syncPilot,0);
  });""")
        for name, content in [('server.py', server), ('workbench.py', workbench)]:
            compile(content, name, 'exec')
        shutil.copytree(formal, target, ignore=source_only(formal))
        for name, content in [('server.py', server), ('workbench.py', workbench), ('index.html', html), ('tasks.js', tasks), ('app.js', app), ('research.js', research)]:
            (target / name).write_text(content)
        for name in ('outer_channels.py', 'outer_workbench.py', 'outer_decision_http.py', 'afr_panel.py', 'afr.html', 'afr.js'):
            shutil.copy2(BOARD / name, target / name)
        shutil.copy2(REPO / 'scripts' / 'afr_command_agent.py', target / 'afr_command_agent.py')
        for source in (BOARD / 'superagent').glob('*.py'):
            if not source.name.startswith('test_'):
                shutil.copy2(source, target / 'superagent' / source.name)
        shutil.copytree(BOARD / 'superagent/agy_sdk', target / 'superagent/agy_sdk',
                        ignore=source_only(BOARD), dirs_exist_ok=True)
        shutil.copytree(BOARD / 'superagent/drivers', target / 'superagent/drivers',
                        ignore=source_only(BOARD), dirs_exist_ok=True)
        # CLI 验收复用仓库中的 Seatbelt 策略。正式安装包没有此 V2 依赖。
        verifier_dir = Path('验收样例/目标驱动CSV')
        (target / verifier_dir).mkdir(parents=True)
        for name in ('verifier.py', 'input.csv'):
            shutil.copy2(BOARD / verifier_dir / name, target / verifier_dir / name)
        blind_data = Path('验收样例/匿名评测')
        (target / blind_data).mkdir(parents=True)
        shutil.copy2(BOARD / blind_data / '留出输入.json', target / blind_data / '留出输入.json')
        ui = target / 'outer-ui'
        ui.mkdir()
        for name in ('app.js', 'style.css', 'outer.js', 'goal_team.js', 'goal_team.css', 'task_presentation.js'):
            shutil.copy2(BOARD / name, ui / name)
        shutil.copytree(BOARD / 'frontend', ui / 'frontend')
        outer_page = (BOARD / 'index.html').read_text().replace('href="/style.css"', 'href="/outer-ui/style.css"').replace('src="/app.js"', 'src="/outer-ui/app.js"')
        (ui / 'index.html').write_text(outer_page)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('formal_source', type=Path)
    parser.add_argument('empty_target', type=Path)
    args = parser.parse_args()
    try:
        prepare(args.formal_source, args.empty_target)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
