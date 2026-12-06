"""验证正式灰度的本机边界与共享前端 ES Module 打包契约。"""
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from formal_outer_canary import (
    ASSETS, FIXTURE, PREFIX, SYNTHETIC_ORDER, TEAM_FIXTURE, TEAM_ORDER, OuterCanary, valid_command, valid_custom_order,
)
from formal_outer_canary_wire import client_ticket, request_nonce, response_proof


REPO = Path(__file__).resolve().parents[1]
BOARD = REPO / "网页工作台"
FRONTEND = BOARD / "frontend"

REQUEST_ID = "11111111-2222-4333-8444-101010101020"
VERSION = dict(ticket_id="wb-" + "a" * 32, request_id=REQUEST_ID, revision=1)
BINDING = dict(VERSION, goal_revision=1, acceptance_revision=1)
CUSTOM_ORDER = dict(workflow="outer", name="自定义工单", goal="制作一份合成演示", acceptance="检查标题",
                    request_id=REQUEST_ID, allow_model_input=True)


class FormalOuterCanaryTests(unittest.TestCase):
    def test_gateway_preserves_builtins_and_requires_explicit_custom_consent(self):
        gateway = OuterCanary.__new__(OuterCanary)
        with patch.object(gateway, "forward") as forward:
            gateway.post(None, "/api/tasks", FIXTURE)
            forward.assert_called_once_with(None, "/api/tasks", SYNTHETIC_ORDER)
            forward.reset_mock()
            gateway.post(None, "/api/tasks", TEAM_FIXTURE)
            forward.assert_called_once_with(None, "/api/tasks", TEAM_ORDER)
            forward.reset_mock()
            for denied in ({**FIXTURE, "goal": "private data"}, {**CUSTOM_ORDER, "allow_model_input": "true"},
                           {**CUSTOM_ORDER, "allow_model_input": False}, {**SYNTHETIC_ORDER, "goal": "modified"}):
                with self.subTest(denied=denied):
                    self.assertEqual(gateway.post(Response(), "/api/tasks", denied)[1], 409)
                    forward.assert_not_called()
            self.assertEqual(gateway.post(Response(), "/api/tasks", {**CUSTOM_ORDER, "attachments": []})[1], 400)
            forward.assert_not_called()
            gateway.post(None, "/api/tasks", CUSTOM_ORDER)
            forward.assert_called_once_with(None, "/api/tasks", CUSTOM_ORDER)

    def test_continue_requires_exact_delivered_base_and_fresh_consent(self):
        request = dict(VERSION, intent="continue", text="增加附录", candidate="b" * 32,
                       artifact_sha256="c" * 64, allow_model_input=True)
        self.assertTrue(valid_command("submit", request))
        for invalid in ({k: v for k, v in request.items() if k != "candidate"},
                        dict(request, question_id="q-" + "1" * 32), dict(request, allow_model_input=False),
                        dict(request, artifact_sha256="invalid"), dict(request, intent="change")):
            self.assertFalse(valid_command("submit", invalid))

    def test_custom_orders_use_exact_schema_and_limits(self):
        self.assertTrue(valid_custom_order(CUSTOM_ORDER))
        self.assertTrue(valid_custom_order(dict(CUSTOM_ORDER, team_review_mode="review_and_decide")))
        teams = {"implementer": {"runtime": "codex-app-server", "model": "gpt-6.2-astra", "effort": "high"}}
        self.assertTrue(valid_custom_order(dict(CUSTOM_ORDER, team_roles=teams)))
        self.assertFalse(valid_custom_order(dict(CUSTOM_ORDER, team_roles={"lead": {"executable": "/bin/sh"}})))
        self.assertFalse(valid_custom_order(dict(CUSTOM_ORDER, team_roles={"lead": None})))
        self.assertTrue(valid_custom_order(dict(CUSTOM_ORDER, goal="目" * 6000, acceptance="好" * 4000)))
        for invalid in (dict(CUSTOM_ORDER, goal=" \n"), dict(CUSTOM_ORDER, goal="目" * 6001),
                        dict(CUSTOM_ORDER, name="a" * 81), dict(CUSTOM_ORDER, acceptance="a" * 4001),
                        dict(CUSTOM_ORDER, goal="\ud800"), dict(CUSTOM_ORDER, goal="x\0y"),
                        dict(CUSTOM_ORDER, goal="\x01" * 6000, acceptance="\x01" * 4000),
                        dict(CUSTOM_ORDER, request_id=TEAM_ORDER["request_id"]),
                        dict(CUSTOM_ORDER, request_id="not-a-valid-uuid"),
                        dict(CUSTOM_ORDER, team_review_mode="custom"), dict(CUSTOM_ORDER, allow_model_input=1),
                        dict(CUSTOM_ORDER, original_file="/local/file"), dict(CUSTOM_ORDER, cwd="/local/folder")):
            with self.subTest(field_changes=[key for key, value in invalid.items() if CUSTOM_ORDER.get(key) != value],
                              changed_lengths=[len(v) for v in invalid.values() if isinstance(v, str)]):
                self.assertFalse(valid_custom_order(invalid))

    def test_home_drafts_read_requires_local_session_and_forwards_the_original_list(self):
        gateway = OuterCanary.__new__(OuterCanary)
        route = PREFIX + "drafts"
        with patch.object(gateway, "forward") as forward:
            handler = Response()
            handler.session = lambda: False
            handler.path = route
            self.assertEqual(gateway.get(handler, route)[1], 403)
            forward.assert_not_called()
            handler.session = lambda: True
            gateway.get(handler, route)
            forward.assert_called_once_with(handler, "/api/outer")

    def test_formal_home_ordinary_decisions_keep_current_actions_and_exclude_unknown(self):
        module = (FRONTEND / "home_queue.js").resolve().as_uri()
        presentation = (BOARD / "task_presentation.js").resolve().as_uri()
        subprocess.run(["node", "--input-type=module", "-e", """
            import assert from 'node:assert/strict';
            const {projectFormalOrdinaryDecisions, ordinaryHomeList} = await import(process.argv[1]);
            const {queueFor,nextAction} = await import(process.argv[2]);
            const task = {id:'wb-existing', name:'合成普通工单', status:'awaiting_approval', version:2, cards:[
              {id:1,state:'open',version:1,title:'原方案',text:'旧原因'},
              {id:2,state:'closed',version:2,title:'已审方案',text:'已处理'},
              {id:3,state:'open',version:2,title:'等待方案审批',text:'需要确认交付范围'},
            ]};
            const rows = projectFormalOrdinaryDecisions([
              task,
              {...task,id:'wb-outdated',cards:[task.cards[0]]},
              {...task,id:'wb-stale',observation_stale:true},
              {...task,id:'wb-blocked',status:'blocked',cards:[],error:'核对本地输入'},
              {...task,id:'wb-paused',status:'paused',cards:[]},
              {...task,id:'wb-budget',status:'budget_exhausted',cards:[]},
              {...task,id:'wb-created',status:'created',cards:[]},
              {...task,id:'wb-revision',status:'completed',cards:[],revision_pending:{state:'suspended'}},
            ], queueFor, (task,card)=>task.version===card.version, nextAction);
            assert.deepEqual(rows.map(({id,panel,anchor})=>[id,panel,anchor]), [
              ['wb-existing','plan','approval'],
              ['wb-blocked','overview','actions'],
              ['wb-paused','overview','actions'],
              ['wb-budget','overview','actions'],
              ['wb-created','overview','actions'],
              ['wb-revision','changes','changes'],
            ]);
            assert.equal(rows[0].reason,'需要确认交付范围');
            assert.equal(rows[0].next,'核对方案并处理待办');
            assert.equal(rows[1].reason,'核对本地输入');
            const delivered = {...task,id:'wb-delivered',status:'completed',cards:[]};
            const stale = {...task,id:'wb-stale',observation_stale:true};
            assert.deepEqual(ordinaryHomeList([task,delivered,stale], rows).map(row=>row.id),
              ['wb-delivered','wb-stale']);
            assert.deepEqual(ordinaryHomeList([task], []).map(row=>row.id), ['wb-existing']);
        """, module, presentation], check=True)

    def test_known_operations_keep_version_binding(self):
        self.assertTrue(valid_command("approve", BINDING))
        self.assertTrue(valid_command("approve", dict(BINDING, require_signoff=True)))
        self.assertFalse(valid_command("approve", dict(BINDING, require_signoff="true")))
        self.assertTrue(valid_command("pause", VERSION))
        self.assertTrue(valid_command("pause", BINDING))
        self.assertFalse(valid_command("pause", dict(VERSION, revision=True)))
        self.assertFalse(valid_command("stop", dict(VERSION, revision=2**53)))
        self.assertFalse(valid_command("get", {"ticket_id": "../another-order"}))
        self.assertFalse(valid_command("lock_blind_ballot", BINDING))

    def test_stopping_a_draft_works_with_new_and_pre_upgrade_web_payloads(self):
        for versions in ({"goal_revision": 0, "acceptance_revision": 0},
                         {"goal_revision": 1, "acceptance_revision": 0}):
            legacy = dict(VERSION, **versions)
            for command in ("pause", "resume", "stop"):
                with self.subTest(command=command, versions=versions):
                    self.assertTrue(valid_command(command, VERSION))
                    self.assertTrue(valid_command(command, legacy))
                    self.assertFalse(valid_command(command, dict(legacy, revision=0)))
                    self.assertFalse(valid_command(command, dict(legacy, goal_revision=False)))
                    self.assertFalse(valid_command(command, dict(legacy, acceptance_revision=-1)))
            self.assertFalse(valid_command("approve", legacy))

    def test_followup_free_text_requires_fresh_explicit_consent(self):
        direction = dict(BINDING, question_id="b" * 32, question_revision=1, candidate_digest="c" * 64)
        self.assertTrue(valid_command("answer_preference", {**direction, "answer": {"option_id": "keep-draft", "text": ""}}))
        self.assertTrue(valid_command("answer_preference", dict(direction, answer={"option_id": "keep-draft"})))
        self.assertFalse(valid_command("answer_preference", dict(direction, answer={"text": " "})))
        opinion = dict(direction, answer={"option_id": "revise", "text": "请调整次序"})
        followup = dict(VERSION, text="添加一个测试", question_id="q-" + "a" * 32,
                        replace_requirement_ids=["req-" + "b" * 32])
        artifact = dict(BINDING, candidate="a" * 32, artifact_sha256="b" * 64)
        self.assertTrue(valid_command("accept_artifact", artifact))
        gateway = OuterCanary.__new__(OuterCanary)
        for command, request in (("answer_preference", opinion), ("submit", followup),
                                 ("return_artifact", dict(artifact, reason="标题需要调整"))):
            with self.subTest(command=command), patch.object(gateway, "forward") as forward:
                self.assertEqual(gateway.post(Response(), PREFIX + command, request)[1], 400)
                self.assertEqual(gateway.post(Response(), PREFIX + command, dict(request, allow_model_input=1))[1], 400)
                forward.assert_not_called()
                allowed = dict(request, allow_model_input=True)
                gateway.post(None, PREFIX + command, allowed)
                forward.assert_called_once_with(None, "/api/outer/" + command, allowed)
                self.assertFalse(valid_command(command, dict(allowed, attachments=[])))
                self.assertFalse(valid_command(command, dict(allowed, revision=0)))
        self.assertFalse(valid_command("answer_preference", dict(opinion, allow_model_input=True,
                                                                 answer={"option_id": "revise", "text": "x" * 2001})))
        self.assertFalse(valid_command("submit", dict(followup, allow_model_input=True,
                                                     replace_requirement_ids=["req-" + "b" * 32] * 2)))
        self.assertFalse(valid_command("submit", dict(followup, allow_model_input=True, thread="existing-thread")))
        self.assertFalse(valid_command("return_artifact", dict(artifact, reason=" ", allow_model_input=True)))

    def test_upgrade_probe_still_checks_a_fixed_article_if_the_first_version_has_changed(self):
        from urllib.error import HTTPError
        from deploy_formal_canary import require_readable_afr_article
        from unittest.mock import Mock

        articles = [dict(kind='article', id='old', revision='1'), dict(kind='article', id='current', revision='2')]
        stale = HTTPError('fixture', 409, '已换版', {}, None)
        fetch = Mock(side_effect=[stale, {'item': articles[1]}])
        require_readable_afr_article(fetch, articles)
        self.assertEqual(fetch.call_count, 2)
        self.assertIn('id=current&revision=2', fetch.call_args.args[0])
        with self.assertRaisesRegex(RuntimeError, '没有可读取的固定版本'):
            require_readable_afr_article(Mock(side_effect=stale), articles)
        with self.assertRaisesRegex(RuntimeError, '固定版本无法读取'):
            require_readable_afr_article(Mock(return_value={'item': articles[0]}), articles[1:])
        with self.assertRaises(HTTPError):
            require_readable_afr_article(Mock(side_effect=HTTPError('fixture', 503, '不可用', {}, None)), articles)

    def test_proposal_request_uses_only_validated_direction_and_current_ticket(self):
        request = dict(VERSION, intent="proposal", direction_owner="owner", allow_model_input=True)
        self.assertTrue(valid_command("submit", request))
        self.assertTrue(valid_command("submit", dict(request, direction_owner="team")))
        for bad in (dict(request, direction_owner="other"), dict(request, text="必须上传"),
                    dict(request, revision=0), dict(request, allow_model_input=False),
                    dict(request, question_id="q-" + "a" * 32)):
            self.assertFalse(valid_command("submit", bad))
        self.assertFalse(valid_command("submit", {k: v for k, v in request.items() if k != "direction_owner"}))

    def test_budget_can_only_extend_current_mandate_by_supported_choices(self):
        request = dict(VERSION, mandate_revision=2, additional_minutes=15, additional_roles=5)
        self.assertTrue(valid_command("extend_team_budget", request))
        self.assertTrue(valid_command("extend_team_budget", dict(request, additional_minutes=0)))
        self.assertTrue(valid_command("extend_team_budget", dict(request, additional_roles=0)))
        for bad in (dict(request, additional_minutes=10), dict(request, additional_minutes=True),
                    dict(request, additional_minutes=0, additional_roles=0), dict(request, mandate_revision=0),
                    dict(request, reason="free input"), dict(request, goal_revision=1)):
            with self.subTest(bad=bad):
                self.assertFalse(valid_command("extend_team_budget", bad))

    def test_proof_binds_method_path_time_and_reply(self):
        key = "ab" * 32
        route = "/api/session"
        with patch("formal_outer_canary_wire.time.time", return_value=1800000000):
            ticket = client_ticket(key, "GET", route)
            nonce = request_nonce(key, "GET", route, ticket)
            self.assertEqual(nonce, ticket.split(".")[0])
            self.assertIsNone(request_nonce(key, "POST", route, ticket))
            self.assertIsNone(request_nonce(key, "GET", route + "?a=1", ticket))
            self.assertIsNone(request_nonce("ba" * 32, "GET", route, ticket))
        with patch("formal_outer_canary_wire.time.time", return_value=1800000021):
            self.assertIsNone(request_nonce(key, "GET", route, ticket))
        self.assertNotEqual(response_proof(key, nonce, 200, b"a"), response_proof(key, nonce, 200, b"b"))
        self.assertNotEqual(response_proof(key, nonce, 200, b"a"), response_proof(key, nonce, 403, b"a"))

    def test_save_team_defaults_gateway_validation(self):
        valid_roles = {"implementer": {"runtime": "codex-app-server", "model": "gpt-6.2-astra", "effort": "high"}}
        self.assertTrue(valid_command("save_team_defaults", {"team_roles": None, "expected_version": 0}))
        self.assertTrue(valid_command("save_team_defaults", {"team_roles": valid_roles, "expected_version": 3}))
        for bad in ({}, {"team_roles": valid_roles}, {"team_roles": {}, "expected_version": 0},
                    {"team_roles": valid_roles, "expected_version": -1},
                    {"team_roles": valid_roles, "expected_version": True},
                    {"team_roles": valid_roles, "expected_version": 0, "extra": 1},
                    {"team_roles": {"lead": {"executable": "/bin/sh"}}, "expected_version": 0},
                    {"team_roles": "codex", "expected_version": 0}):
            with self.subTest(bad=bad):
                self.assertFalse(valid_command("save_team_defaults", bad))
        gateway = OuterCanary.__new__(OuterCanary)
        payload = {"team_roles": valid_roles, "expected_version": 1}
        with patch.object(gateway, "forward") as forward:
            gateway.post(None, PREFIX + "save_team_defaults", payload)
            forward.assert_called_once_with(None, "/api/outer/save_team_defaults", payload)
            forward.reset_mock()
            self.assertEqual(gateway.post(Response(), PREFIX + "save_team_defaults", {"team_roles": {}, "expected_version": 0})[1], 400)
            forward.assert_not_called()

    def test_unified_frontend_modules_have_no_string_patching_and_complete_asset_whitelists(self):
        script = (Path(__file__).with_name("prepare_formal_canary.py")).read_text(encoding="utf-8")
        compile(script, "prepare_formal_canary.py", "exec")
        # 确认 prepare_formal_canary.py 不再对 网页工作台/ 的任何 JS/HTML/CSS 做字符串拼接替换
        for forbidden in ("build_canary_workbench_app", "HOME_QUEUE_CSS", "outer.index(", "formal_home_goal_queue.js",
                          "'/api/outer-canary/tasks", "ALLOW_PLAIN_CREATION=false"):
            self.assertNotIn(forbidden, script)
        # 确认 formal_bridge.js 先挂载 homeQueue 再在 start() 中调用 initRoute()
        bridge_src = (FRONTEND / "formal_bridge.js").read_text(encoding="utf-8")
        self.assertLess(bridge_src.index("const homeQueue = mountFormalGoalQueue"), bridge_src.index("homeQueue?.initRoute();"))
        # 确认所有 frontend/*.js 模块均已登记在正式灰度 ASSETS 与独立工作台 server.py 白名单中
        server_src = (BOARD / "server.py").read_text(encoding="utf-8")
        pilot_src = (Path(__file__).with_name("prepare_formal_outer_pilot.py")).read_text(encoding="utf-8")
        frontend_js = sorted(p.name for p in FRONTEND.glob("*.js"))
        self.assertGreaterEqual(len(frontend_js), 14)
        for name in frontend_js:
            self.assertIn(f"/outer-canary/frontend/{name}", ASSETS)
            self.assertEqual(ASSETS[f"/outer-canary/frontend/{name}"], f"frontend/{name}")
            self.assertIn(f"frontend/{name}", server_src)
            self.assertIn(f"'{name}'", pilot_src)

    def test_prepare_formal_canary_copies_workbench_assets_verbatim_with_explicit_config(self):
        from deploy_formal_canary import require_candidate_layout
        import prepare_formal_canary
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            formal = root / "legacy"
            formal.mkdir()
            (formal / "server.py").write_text(
                "import research_library\n"
                "class H:\n"
                "    def do_POST(self):\n"
                "        if True:\n"
                "            if True:\n"
                "                if True:\n"
                "                    result = workbench.create(body)\n"
                "            if path.startswith('/api/afr-handoff/'):\n"
                "                pass\n"
                "    def do_GET(self):\n"
                "        if route.startswith('/api/afr-handoff/'):\n"
                "            pass\n"
                "        files['/intake_dialog.js']='intake_dialog.js'\n"
                "        self.respond(file.read_bytes(), types[file.suffix])\n"
                "def main():\n"
                "    args = parser.parse_args()\n"
                "    if True:\n"
                "        server.task_actions = threading.Lock()\n",
                encoding="utf-8",
            )
            selects = "".join(
                f'<select id="{p}-{r}"><option value="x">x</option></select>'
                for p in ("create", "change") for r in ("plan", "execute", "review")
            ) + '<select id="reviewer-model"><option value="x">x</option></select>'
            (formal / "index.html").write_text(
                '<!doctype html><html><head><script src="app.js" defer></script></head><body>'
                f'{selects}'
                '<dialog id="task-dialog"><form id="draft-form">'
                '<textarea id="task-acceptance" name="acceptance" rows="2" maxlength="4000"></textarea>'
                '<fieldset class="model-fields"><legend>角色与模型</legend><div class="wb-actions"><button data-role-preset="codex">x</button></div><label for="create-plan"></label></fieldset>'
                '<button type="submit">提交<span>→</span></button></form></dialog>'
                '<dialog id="change-dialog"><form id="change-form"><textarea id="change-text"></textarea>'
                '<fieldset class="model-fields"><legend>角色与模型</legend><label for="change-plan"></label></fieldset></form></dialog></body></html>',
                encoding="utf-8",
            )
            (formal / "tasks.js").write_text(
                "import {queueFor, nextAction, modelFor} from './task_presentation.js';\n"
                "(() => {\n"
                "  const form = document.querySelector('#draft-form');\n"
                "  function approvals(task) {\n"
                "    return task.cards.filter(card => card.state === 'open').map(card => {\n"
                "      const applicable = connected && !task.observation_stale && !task.runs?.some(r=>r.state==='unknown') && !task.revision_pending && !task.paused && card.binding?.approval === task.approval?.id\n"
                "        && card.binding?.version === task.version;\n"
                "      return '';\n"
                "    }).join('');\n"
                "  }\n"
                "  function renderInto(target, markup) {\n"
                "    target.innerHTML=markup;\n"
                "    if(keep)target.querySelectorAll('details');\n"
                "  }\n"
                "  function render() {\n"
                "    const d='<div class=\"next-action\"></div><form class=\"mission-section\" data-research-follow=\"1\"></form>';\n"
                "    const sw='<div class=\"wb-actions\">${tasks.map(t=>`<button class=\"secondary-button\" data-wb-select=\"${t.id}\">${html(t.name)}</button>`).join('')}</div>';\n"
                "    const h='<h2>任务审批</h2>当前没有新的任务审批。<h2>我的工单</h2>';\n"
                "    if (!tasks.some(task => task.id === selected)) {}\n"
                "    const list=visible.map(task=>`<button aria-pressed=\"${task.id===selected}\"></button>`).join('');\n"
                "    const showDetail=current && (queue==='all'||visible.some(t=>t.id===selected));\n"
                "    const out=`${list?`<div class=\"wb-grid\"><div class=\"wb-list\">${list}</div>${selectedDetail}</div>`:''}`;\n"
                "    const st='a'+(Array.from(form.elements).some(s=>s.value==='x')?'x':'全链使用 Codex，不依赖 DSH 连接。');\n"
                "    return [d,sw,h,out,st];\n"
                "  }\n"
                "  function init() {\n"
                "    reviewerForm.elements.model.value='deepseek-dsh';\n"
                "    for(const role of ['plan','execute','review'])changeForm.elements['model_'+role].value=modelFor(task,role);\n"
                "    if(button.hasAttribute('data-reset-focus')){\n"
                "      if(visible.length&&!visible.some(t=>t.id===selected)){}\n"
                "    }\n"
                "    if(button.dataset.rolePreset){\n"
                "      return;\n"
                "    }\n"
                "    if (button.dataset.wbSelect) {\n"
                "      syncTaskURL();\n"
                "      render();\n"
                "      return;\n"
                "    }\n"
                "    const action = button.dataset.wbAnswer;\n"
                "  }\n"
                "  form.addEventListener('input', () => { requestId = null; });\n"
                "  form.addEventListener('submit', async event => {\n"
                "    if (working) return;\n"
                "    working = true;\n"
                "    const button = form.querySelector('[type=submit]');\n"
                "    void button;\n"
                "  });\n"
                "  start();\n"
                "})();\n",
                encoding="utf-8",
            )
            bundle = root / "bundle"
            prepare_formal_canary.prepare(formal, bundle)
            require_candidate_layout(bundle)

            front = bundle / "front"
            ui = front / "outer-canary"
            # 所有主前端文件必须逐字节原样复制，零字符串改写
            for name in ("app.js", "outer.js", "goal_team.js", "style.css", "task_presentation.js"):
                self.assertEqual((ui / name).read_bytes(), (BOARD / name).read_bytes(), f"{name} should be copied verbatim")
            self.assertEqual((ui / "index.html").read_bytes(), (BOARD / "workbench_canary.html").read_bytes())
            for mod in FRONTEND.glob("*.js"):
                if mod.name == "entry_config.js":
                    text = (ui / "frontend/entry_config.js").read_text(encoding="utf-8")
                    self.assertIn("FORMAL_CANARY_CONFIG", text)
                    self.assertNotIn("STANDALONE_CONFIG", text)
                else:
                    self.assertEqual((ui / "frontend" / mod.name).read_bytes(), mod.read_bytes())
            # 检查生成的正式 tasks.js 与所有前端模块语法全部合法
            for js_file in [front / "tasks.js", ui / "app.js", ui / "outer.js", ui / "goal_team.js", *(ui / "frontend").glob("*.js")]:
                chk = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, check=False)
                self.assertEqual(chk.returncode, 0, f"{js_file}: {chk.stderr}")

            probe = r"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const generated = fs.readFileSync(process.argv[1], 'utf8');
const marker = "  const teamMode = node('#outer-goal-team');";
assert.notEqual(generated.indexOf(marker), -1);
const boot = generated.slice(generated.indexOf(marker), generated.lastIndexOf('})();'))
  .replace("import('./outer-canary/frontend/formal_bridge.js')", 'loadBridge()');
const origin = 'http://127.0.0.1:8765';
async function run(path, navigateDuringLoad) {
  let started = false, runningWhenBridgeLoads, assigned, modal, fallback;
  const team = {checked:true};
  const location = {href:origin + path, assign(url) { assigned = url.pathname + url.search; }};
  const history = {replaceState(_state, _title, url) { location.href = url.href; }};
  await vm.runInNewContext('(async()=>{ let formal, homeQueue; ' + boot + '})()', {
    URL, location, history,
    node: selector => selector === '#outer-goal-team' ? team : {before(message) { fallback = message.children[1].href; }},
    start: () => { started = true; },
    showModal: id => { modal = id; },
    document: {createElement: () => ({setAttribute() {}, append(...children) { this.children = children; }})},
    loadBridge: async () => {
      runningWhenBridgeLoads = started;
      if (navigateDuringLoad) location.href = origin + '/#library';
      throw Error('503');
    },
  });
  assert.equal(runningWhenBridgeLoads, true);
  return {assigned, modal, fallback, checked:team.checked, href:location.href};
}

assert.equal((await run('/?goal=wb-a&goal_panel=artifacts#tasks')).assigned, '/workbench?goal=wb-a&goal_panel=artifacts');
assert.equal((await run('/?outer_event=evt-a&goal_panel=decision#tasks')).assigned, '/workbench?outer_event=evt-a&goal_panel=decision');
assert.equal((await run('/?station=flight&ledger=1#tasks')).assigned, '/workbench?station=flight&ledger=1');
assert.equal((await run('/?goal=wb-a#tasks', true)).assigned, undefined);
assert.equal((await run('/?goal=wb-a#library')).fallback, '/workbench');
const plain = await run('/?new=plain#tasks');
assert.equal(plain.modal, '#task-dialog');
assert.equal(plain.checked, false);
assert.equal(plain.href, origin + '/#tasks');
"""
            chk = subprocess.run(["node", "--input-type=module", "-e", probe, str(front / "tasks.js")],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(chk.returncode, 0, chk.stderr)

    def test_read_only_boot_does_not_load_the_blind_panel(self):
        probe = r"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const modules = new Map();
function load(filename) {
  if (!modules.has(filename)) {
    modules.set(filename, new vm.SourceTextModule(fs.readFileSync(filename, 'utf8'), {identifier:filename}));
  }
  return modules.get(filename);
}
const app = load(path.resolve(process.argv[1], 'app.js'));
await app.link((specifier, parent) => {
  assert.doesNotMatch(specifier, /\/(blind_review|dom_helpers)\.js$/);
  return load(path.resolve(path.dirname(parent.identifier), specifier));
});
assert.equal(app.status, 'linked');
"""
        chk = subprocess.run(["node", "--experimental-vm-modules", "--input-type=module", "-e", probe, str(BOARD)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(chk.returncode, 0, chk.stderr)

    def test_direct_deep_links_fallback_to_workbench_when_stage_import_fails(self):
        probe = r"""
import fs from 'node:fs';
import vm from 'node:vm';

const { mountFormalGoalQueue } = await import(process.argv[1]);
const boot = fs.readFileSync(process.argv[2], 'utf8');

function makeEl() {
  return {
    hidden: false, dataset: {}, className: '', textContent: '', innerHTML: '', value: '',
    attributes: {},
    classList: { add() {}, remove() {}, toggle() {} },
    setAttribute(k, v) { this.attributes[k] = v; },
    removeAttribute(k) { delete this.attributes[k]; },
    addEventListener() {},
    replaceChildren() {},
    append() {},
    closest() { return makeEl(); },
    contains() { return false; },
    querySelector() { return makeEl(); },
    querySelectorAll() { return []; },
    focus() {},
  };
}

async function runCase(search, hash, view = 'tasks') {
  let assigned = null;
  const loc = { origin: 'http://127.0.0.1:8765', href: 'http://127.0.0.1:8765/' + search + hash, search, hash, assign(u) { assigned = u; } };
  const hist = { state: null, pushState() {}, replaceState(_s, _t, url) {
    Object.assign(loc, { href: url.href, search: url.search, hash: url.hash });
  } };
  const bootCtx = vm.createContext({ URL, URLSearchParams, location: loc, history: hist });
  vm.runInContext(boot, bootCtx);
  const afterBoot = new URL(loc.href);
  const shellRoute = new URL(afterBoot.href);
  shellRoute.hash = view;
  hist.replaceState(null, '', shellRoute);

  globalThis.location = loc;
  globalThis.history = hist;
  globalThis.window = { addEventListener() {}, scrollTo() {}, location: loc, history: hist };
  globalThis.document = {
    hidden: false, body: makeEl(), activeElement: null,
    createElement: () => makeEl(),
    getElementById: () => makeEl(),
    querySelector: () => makeEl(),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  globalThis.HTMLElement = class {};
  globalThis.MutationObserver = class { observe() {} };

  let importCalls = 0;
  const api = mountFormalGoalQueue(makeEl(), makeEl(), async () => {}, () => {}, {
    stageRoot: makeEl(),
    canaryRequest: async () => ({}),
    importModule: async () => { importCalls += 1; throw new Error('503'); },
    fetchImpl: async () => ({ ok: false, status: 503 }),
  });
  api.initRoute();
  await new Promise(resolve => setTimeout(resolve, 20));
  return { assigned, importCalls, afterBoot };
}

const ticketFallback = await runCase('?goal=wb-abc123', '#artifacts');
const explicitPanel = await runCase('?goal=wb-abc123&goal_panel=checks', '#artifacts');
const eventFallback = await runCase('?outer_event=evt-999', '#decision');
const ledgerFallback = await runCase('?station=flight&ledger=1', '#tasks');
const unrelatedView = await runCase('?goal=wb-abc123', '#library', 'library');
const unrelatedAnchor = await runCase('?task=wb-abc123', '#artifacts');
for (const [label, res] of [['ticket', ticketFallback], ['event', eventFallback], ['ledger', ledgerFallback]]) {
  if (res.importCalls < 1) throw new Error(label + ' did not exercise dynamic import failure');
}
if (ticketFallback.assigned !== 'http://127.0.0.1:8765/workbench?goal=wb-abc123&goal_panel=artifacts') {
  throw new Error('ticket fallback mismatch: ' + ticketFallback.assigned);
}
if (explicitPanel.assigned !== 'http://127.0.0.1:8765/workbench?goal=wb-abc123&goal_panel=checks') {
  throw new Error('explicit section was overwritten: ' + explicitPanel.assigned);
}
if (eventFallback.assigned !== 'http://127.0.0.1:8765/workbench?outer_event=evt-999&goal_panel=decision') {
  throw new Error('event fallback mismatch: ' + eventFallback.assigned);
}
if (ledgerFallback.assigned !== 'http://127.0.0.1:8765/workbench?station=flight') {
  throw new Error('ledger fallback mismatch: ' + ledgerFallback.assigned);
}
if (unrelatedView.afterBoot.hash !== '#library' || unrelatedView.assigned || unrelatedAnchor.afterBoot.searchParams.has('goal_panel')) {
  throw new Error('non-team route was changed');
}
console.log('DEEP_LINK_FALLBACK_OK');
process.exit(0);
"""
        res = subprocess.run(
            ["node", "--input-type=module", "-e", probe,
             (FRONTEND / "home_queue.js").resolve().as_uri(),
             str(Path(__file__).with_name("formal_ticket_route.js"))],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("DEEP_LINK_FALLBACK_OK", res.stdout)

    def test_home_queue_search_clear_cancel_and_retry_recovery(self):
        probe = r"""
import assert from 'node:assert/strict';

const { mountFormalGoalQueue } = await import(process.argv[1]);
const { FORMAL_CANARY_CONFIG } = await import(process.argv[2]);

function makeEl(tag, id = '', cls = '') {
  const listeners = new Map();
  return {
    tagName: tag.toUpperCase(), id, className: cls, hidden: false, open: false, value: '', textContent: '',
    dataset: {}, children: [], parentNode: null, isConnected: true, href: '',
    classList: {
      _s: new Set(cls ? cls.split(/\s+/) : []),
      add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      toggle(c, f) { f ? this._s.add(c) : this._s.delete(c); },
    },
    attributes: new Map(),
    setAttribute(k, v) { this.attributes.set(k, String(v)); },
    removeAttribute(k) { this.attributes.delete(k); },
    append(...nodes) { for (const n of nodes) if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
    addEventListener(t, fn) { (listeners.get(t) || listeners.set(t, []).get(t)).push(fn); },
    dispatch(t, ev = {}) { for (const fn of (listeners.get(t) || [])) fn({ target: this, button: 0, preventDefault() {}, ...ev }); },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const match = n => (
        (sel === 'h2' && n.tagName === 'H2') || (sel === 'ul' && n.tagName === 'UL') ||
        (sel === 'button' && n.tagName === 'BUTTON') || (sel === 'summary' && n.tagName === 'SUMMARY') ||
        (sel === 'nav' && n.tagName === 'NAV') || (sel === 'a' && n.tagName === 'A') ||
        (sel === '.goal-count' && n.classList._s.has('goal-count')) ||
        (sel === '.desk-more-decisions' && n.classList._s.has('desk-more-decisions')) ||
        (sel === '.goal-empty' && n.classList._s.has('goal-empty')) ||
        (sel === '.goal-home-groups' && n.classList._s.has('goal-home-groups')) ||
        (sel === '[role=status]' && n.attributes.get('role') === 'status') ||
        (sel === '[data-desk-list]' && 'deskList' in n.dataset) ||
        (sel === '[data-home-key]' && 'homeKey' in n.dataset) ||
        (sel === '.is-decision' && n.classList._s.has('is-decision'))
      );
      const walk = n => { for (const c of n.children) { if (match(c)) out.push(c); walk(c); } };
      walk(this);
      return out;
    },
    closest(sel) {
      let cur = this;
      while (cur) {
        if (sel === '.view-panel' && cur.classList._s.has('view-panel')) return cur;
        if (sel === '[data-summary-action]' && 'summaryAction' in cur.dataset) return cur;
        if (sel === '[hidden]' && cur.hidden) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    contains(n) { let c = n; while (c) { if (c === this) return true; c = c.parentNode; } return false; },
    focus() {}, scrollIntoView() {},
  };
}

function setupFixture({ failAttempts = 0, draftsShouldFail = false } = {}) {
  const byId = new Map();
  const reg = el => { if (el.id) byId.set(el.id, el); return el; };
  const taskView = reg(makeEl('section', 'view-tasks', 'view-panel'));
  const approvalView = reg(makeEl('section', 'view-approvals', 'view-panel'));
  const decisions = reg(makeEl('section', 'formal-home-decisions'));
  decisions.append(
    makeEl('h2'), makeEl('span', '', 'goal-count'), makeEl('ul'),
    (() => { const d = makeEl('details', '', 'desk-more-decisions'); d.append(makeEl('summary'), makeEl('ul')); return d; })(),
    makeEl('p', '', 'goal-empty'), makeEl('button'),
  );
  const root = reg(makeEl('section', 'formal-goal-home'));
  root.append(makeEl('h2'), makeEl('div', '', 'goal-home-groups'), makeEl('nav'));
  const stageRoot = reg(makeEl('section', 'formal-goal-stage')); stageRoot.hidden = true;
  const listSwitch = reg(makeEl('nav', 'desk-order-switch'));
  const btnTeam = makeEl('button'); btnTeam.dataset.deskList = 'team';
  const btnOrd = makeEl('button'); btnOrd.dataset.deskList = 'ordinary';
  const homeSearch = reg(makeEl('input', 'desk-home-search'));
  const ledgerLink = reg(makeEl('a', 'desk-open-ledger')); ledgerLink.href = 'http://127.0.0.1:8765/workbench';
  listSwitch.append(btnTeam, btnOrd, homeSearch, ledgerLink);
  const navLedger = reg(makeEl('button', 'nav-team-ledger'));
  const summaryStrip = reg(makeEl('div', 'desk-summary-strip'));
  const pillDecision = makeEl('button', '', 'is-decision'); pillDecision.dataset.summaryAction = 'decision';
  const pillFlight = makeEl('button'); pillFlight.dataset.summaryAction = 'flight';
  summaryStrip.append(pillDecision, pillFlight);
  taskView.append(summaryStrip, decisions, listSwitch, root, stageRoot);
  const approvals = reg(makeEl('section', 'formal-goal-approvals'));
  const appStatus = makeEl('p', 'approval-status'); appStatus.setAttribute('role', 'status');
  approvals.append(makeEl('a'), appStatus);
  approvalView.append(approvals);
  reg(makeEl('p', 'formal-home-ordinary-status'));
  const codexStatus = reg(makeEl('p', 'formal-home-codex-status'));
  const teamReceipt = reg(makeEl('p', 'formal-home-team-receipt'));
  const taskDialog = reg(makeEl('dialog', 'task-dialog')); taskDialog.open = false;

  const assigned = [];
  const importedUrls = [];
  const failedCache = new Set();
  const openedStations = [];
  const openedOrdinary = [];
  let goalAttempts = 0;
  let searchChangedCount = 0;
  let clearOrdinaryCalled = 0;
  let failDrafts = draftsShouldFail;

  globalThis.location = { origin: 'http://127.0.0.1:8765', href: 'http://127.0.0.1:8765/#tasks', hash: '#tasks', search: '', assign(u) { assigned.push(String(u)); } };
  globalThis.history = { state: null, replaceState() {} };
  globalThis.window = { addEventListener() {}, scrollTo() {} };
  globalThis.matchMedia = () => ({ matches: true });
  globalThis.requestAnimationFrame = fn => fn();
  globalThis.HTMLElement = Object;
  globalThis.MutationObserver = class { observe() {} };
  globalThis.document = {
    hidden: false, activeElement: null,
    getElementById: id => byId.get(id) || null,
    querySelector: () => null,
    createElement: tag => makeEl(tag),
    createTextNode: text => Object.assign(makeEl('text'), { textContent: text }),
    addEventListener() {},
  };

  const api = mountFormalGoalQueue(decisions, root, async () => {}, (id, panel, anchor) => {
    openedOrdinary.push([id, panel, anchor]);
  }, {
    stageRoot,
    canaryRequest: async () => ({}),
    onSearchChange: () => { searchChangedCount++; },
    clearOrdinaryFocus: () => { clearOrdinaryCalled++; },
    navigateView() {},
    config: FORMAL_CANARY_CONFIG,
    fetchImpl: async () => {
      if (failDrafts) throw new Error('network down');
      return { ok: true, status: 200, json: async () => ({ enabled: true, goal_team_enabled: true, drafts: [] }) };
    },
    importModule: async spec => {
      importedUrls.push(spec);
      if (failedCache.has(spec)) throw new Error('cached failure: ' + spec);
      if (spec.includes('goal_team.js')) {
        goalAttempts += 1;
        if (goalAttempts <= failAttempts) {
          failedCache.add(spec);
          throw new Error('transient 503');
        }
        return {
          projectGoalRow: r => r,
          sortQueue: r => r,
          mountGoalTeam: () => ({
            applyInitialData() {}, open() {}, openLedger(station) { openedStations.push(station); },
            register() {}, closeToHome() {}, refresh() {},
          }),
        };
      }
      return {};
    },
  });

  return {
    api, decisions, listSwitch, homeSearch, btnOrd, taskView, stageRoot, codexStatus, teamReceipt,
    navLedger, summaryStrip, pillDecision, pillFlight, taskDialog,
    assigned, importedUrls, openedStations, openedOrdinary,
    setFailDrafts: v => { failDrafts = v; },
    getSearchChangedCount: () => searchChangedCount,
    getClearOrdinaryCalled: () => clearOrdinaryCalled,
  };
}

// 1) 团队接口失败时清空筛选并保留普通工单与上单回执链接；点击普通待办或切普通列表时取消挂起的团队导航
{
  const f = setupFixture({ failAttempts: 99 });
  f.api.setOrdinary([{ key: 'ordinary:t1', id: 't1', title: '甲工单', station: 'decision', label: '待审批', reason: '需确认', action: '查看原单审批', panel: 'plan', anchor: 'approval' }]);
  const ordTasks = [{ id: 't2', name: '乙工单' }, { id: 't3', name: '丙工单' }];
  f.homeSearch.value = '乙';
  f.homeSearch.dispatch('input');
  assert.equal(f.api.hasSearch(), true);
  assert.deepEqual(f.api.filterOrdinary(ordTasks).map(t => t.id), ['t2']);

  f.api.notifyDeferredResult({ ticket_id: 'wb-registered' });
  f.setFailDrafts(true);
  const beforeCount = f.getSearchChangedCount();
  f.decisions.querySelector('button').dispatch('click');
  await new Promise(r => setTimeout(r, 20));
  assert.equal(f.listSwitch.hidden, true);
  assert.equal(f.api.hasSearch(), false);
  assert.equal(f.homeSearch.value, '');
  assert.ok(f.getSearchChangedCount() > beforeCount);
  assert.deepEqual(f.api.filterOrdinary(ordTasks).map(t => t.id), ['t2', 't3']);
  assert.match(f.codexStatus.textContent, /暂无法核对/);
  assert.equal(f.teamReceipt.querySelector('a').href, 'http://127.0.0.1:8765/workbench?goal=wb-registered');

  const p1 = f.api.openTeamLedger('');
  f.decisions.querySelector('ul').children[0].querySelector('button').dispatch('click');
  assert.deepEqual(f.openedOrdinary, [['t1', 'plan', 'approval']]);
  assert.equal(await p1, 'cancelled');
  assert.equal(f.stageRoot.hidden, true);
  assert.equal(f.getClearOrdinaryCalled(), 0);

  const p2 = f.api.openTeamLedger('');
  f.btnOrd.dispatch('click');
  assert.equal(f.taskView.dataset.deskList, 'ordinary');
  assert.equal(await p2, 'cancelled');
}

// 2) openTeamResult 导航代次变化或弹窗打开时取消切换、保留上单链接且不 location.assign
{
  const f = setupFixture({ failAttempts: 99 });
  const staleToken = f.api.navToken();
  f.api.cancelPendingNavigation();
  const r1 = await f.api.openTeamResult({ ticket_id: 'wb-prev-A' }, { expectedToken: staleToken });
  assert.equal(r1, 'cancelled');
  assert.equal(f.assigned.length, 0);
  assert.equal(f.teamReceipt.querySelector('a').href, 'http://127.0.0.1:8765/workbench?goal=wb-prev-A');

  const curToken = f.api.navToken();
  f.taskDialog.open = true;
  const r2 = await f.api.openTeamResult({ ticket_id: 'wb-prev-1' }, { expectedToken: curToken });
  assert.equal(r2, 'cancelled');
  assert.equal(f.assigned.length, 0);
  assert.equal(f.teamReceipt.querySelector('a').href, 'http://127.0.0.1:8765/workbench?goal=wb-prev-1');
}

// 3) 首次加载 goal_team.js 失败后再次点击通过 ?retry=1 恢复；持续失败时侧栏与摘要条回退 /workbench?station=...
{
  const a = setupFixture({ failAttempts: 1 });
  a.navLedger.dispatch('click');
  await new Promise(r => setTimeout(r, 20));
  assert.deepEqual(a.assigned, ['http://127.0.0.1:8765/workbench']);
  a.navLedger.dispatch('click');
  await new Promise(r => setTimeout(r, 20));
  assert.deepEqual(a.openedStations, ['']);
  assert.equal(a.stageRoot.hidden, false);
  assert.ok(a.importedUrls.some(u => u.includes('goal_team.js?retry=1')));

  const b = setupFixture({ failAttempts: 99 });
  b.navLedger.dispatch('click');
  await new Promise(r => setTimeout(r, 20));
  b.summaryStrip.dispatch('click', { target: b.pillFlight });
  await new Promise(r => setTimeout(r, 20));
  b.summaryStrip.dispatch('click', { target: b.pillDecision });
  await new Promise(r => setTimeout(r, 20));
  assert.deepEqual(b.assigned, [
    'http://127.0.0.1:8765/workbench',
    'http://127.0.0.1:8765/workbench?station=flight',
    'http://127.0.0.1:8765/workbench?station=decision',
  ]);
}
console.log('HOME_QUEUE_MODULE_OK');
process.exit(0);
"""
        res = subprocess.run(
            ["node", "--input-type=module", "-e", probe,
             (FRONTEND / "home_queue.js").resolve().as_uri(),
             (FRONTEND / "config.js").resolve().as_uri()],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("HOME_QUEUE_MODULE_OK", res.stdout)

    def test_canary_gateway_routes_stream_stats_templates_and_local_refs_safely(self):
        gateway = OuterCanary.__new__(OuterCanary)
        gateway.port = 18765
        gateway.secret = "a" * 64
        gateway.origin = "http://127.0.0.1:18765"

        # 校验新增命令白名单与参数边界
        self.assertTrue(valid_command("save_templates", {"templates": [], "expected_version": 0}))
        self.assertFalse(valid_command("save_templates", {"templates": [{}] * 25, "expected_version": 0}))
        for invalid_text in (chr(0xD800), float("nan")):
            self.assertFalse(valid_command("save_templates", {"templates": [{"goal": invalid_text}], "expected_version": 0}))
        self.assertTrue(valid_command("inspect_local_refs", {"path": "/tmp/example"}))
        self.assertFalse(valid_command("inspect_local_refs", {"path": "/tmp/example", "extra": 1}))
        self.assertFalse(valid_command("inspect_local_refs", {"path": ""}))
        session = "b" * 32
        ticket = {"ticket_id": "wb-" + "a" * 32, "revision": 1, "board_session": session}
        confirmation = {"board_id": "board-" + "a" * 32, "use_all_recommended": True, "board_session": session}
        self.assertTrue(valid_command("decision_board", {**ticket, "round_index": 1}))
        self.assertFalse(valid_command("decision_board", {**ticket, "round_index": 3}))
        self.assertFalse(valid_command("decision_board", {**ticket, "extra": 1}))
        self.assertTrue(valid_command("decision_board_submit", confirmation))
        self.assertFalse(valid_command("decision_board_submit", {**confirmation, "board_id": ""}))
        self.assertFalse(valid_command("decision_board_submit", {**confirmation, "use_all_recommended": "yes"}))

        class DummyHandler:
            def __init__(self, path):
                self.path = path
                self.status = None
                self.headers = []
                self.wfile = io.BytesIO()
                self.connection = None

            def session(self):
                return True

            def json_response(self, payload, status=200):
                self.status = status
                return payload, status

            def send_response(self, status):
                self.status = status

            def send_header(self, k, v):
                self.headers.append((k, v))

            def end_headers(self):
                pass

        # GET team-stats / templates 透传到侧服务
        with patch.object(gateway, "forward", return_value=({"ok": True}, 200)) as fwd:
            h1 = DummyHandler("/api/outer-canary/team-stats?days=30")
            gateway.get(h1, "/api/outer-canary/team-stats")
            fwd.assert_called_once_with(h1, "/api/outer/team-stats?days=30")
            fwd.reset_mock()
            h2 = DummyHandler("/api/outer-canary/templates")
            gateway.get(h2, "/api/outer-canary/templates")
            fwd.assert_called_once_with(h2, "/api/outer/templates")
            fwd.reset_mock()
            h3 = DummyHandler("/api/outer-canary/agy-status")
            gateway.get(h3, "/api/outer-canary/agy-status")
            fwd.assert_called_once_with(h3, "/api/outer/agy-status")
            fwd.reset_mock()
            h4 = DummyHandler("/api/outer-canary/steward-insights")
            gateway.get(h4, "/api/outer-canary/steward-insights")
            fwd.assert_called_once_with(h4, "/api/outer/steward-insights")

        # GET stream 非法 ticket_id 直接拦截
        bad_stream = DummyHandler("/api/outer-canary/stream?ticket_id=bad-id")
        self.assertEqual(gateway.get(bad_stream, "/api/outer-canary/stream")[1], 400)
        for endpoint, query in (("stream", "ticket_id=&other=1"), ("team-stats", "days=30&days=31"),
                                ("team-stats", "days=0"), ("templates", "extra=1"),
                                ("agy-status", "extra=1"), ("steward-insights", "extra=1")):
            route = "/api/outer-canary/" + endpoint
            self.assertEqual(gateway.get(DummyHandler(route + "?" + query), route)[1], 400)

        # GET stream 正常输出 SSE snapshot 帧
        sample_ticket = "wb-" + "a" * 32
        ok_stream = DummyHandler("/api/outer-canary/stream?ticket_id=" + sample_ticket)
        with patch.object(gateway, "_side_session", return_value={"Cookie": "s=1"}), \
                patch.object(gateway, "_request", side_effect=[
                    (200, {}, b'{"enabled":true,"drafts":[{"id":"' + sample_ticket.encode() + b'","name":"local-fixture"}]}'),
                    (200, {}, b'{"id":"' + sample_ticket.encode() + b'","status":"AUTHORIZED","files":["synthetic.md"]}'),
                ]):
            gateway.stream(ok_stream, sample_ticket, max_ticks=1, poll_interval=0)
        self.assertEqual(ok_stream.status, 200)
        stream_text = ok_stream.wfile.getvalue().decode("utf-8")
        self.assertIn("event: snapshot\n", stream_text)
        self.assertIn(sample_ticket, stream_text)
        self.assertEqual(json.loads(stream_text.split("data: ", 1)[1]),
                         {"enabled": True, "drafts": [], "change": 1, "ticket": {"id": sample_ticket}})
        self.assertIn(("Connection", "close"), ok_stream.headers)
        self.assertTrue(ok_stream.close_connection)

        # 回环身份已验证也不能把另一张单推给当前已绑定的流。
        wrong = DummyHandler("/api/outer-canary/stream?ticket_id=" + sample_ticket)
        with patch.object(gateway, "_side_session", return_value={"Cookie": "s=1"}), \
                patch.object(gateway, "_request", side_effect=[
                    (200, {}, b'{"enabled":true,"drafts":[]}'),
                    (200, {}, b'{"id":"wrong-ticket"}'),
                ]):
            gateway.stream(wrong, sample_ticket, max_ticks=1, poll_interval=0)
        self.assertEqual(wrong.wfile.getvalue(), b"")

    def test_pure_agy_followup_commands_and_missing_consent_409_wording(self):
        tid = "wb-" + "b" * 32
        qid = "q-" + "1" * 32
        pref_id = "2" * 32
        cand = "3" * 32
        # 纯 AGY 澄清、退回、偏好答复仅带 allow_antigravity_input=True（不含 allow_model_input）必须放行
        self.assertTrue(valid_command("submit", {
            "ticket_id": tid, "revision": 2, "question_id": qid,
            "text": "按方案 A", "request_id": REQUEST_ID, "allow_antigravity_input": True,
        }))
        self.assertTrue(valid_command("return_artifact", {
            "ticket_id": tid, "revision": 2, "goal_revision": 1, "acceptance_revision": 1,
            "candidate": cand, "artifact_sha256": "a" * 64,
            "reason": "补充边界测试", "request_id": REQUEST_ID, "allow_antigravity_input": True,
        }))
        self.assertTrue(valid_command("answer_preference", {
            "ticket_id": tid, "revision": 2, "goal_revision": 1, "acceptance_revision": 1,
            "question_id": pref_id, "question_revision": 1, "candidate_digest": "b" * 64,
            "answer": {"option_id": "opt-a", "text": "偏向方案 A"},
            "request_id": REQUEST_ID, "allow_antigravity_input": True,
        }))
        self.assertTrue(valid_command("apply_steward_insight", {
            "insight_id": "route-opt-1", "action": "apply", "preset_id": "all_antigravity", "expected_version": 1,
        }))
        # 纯 AGY 建单未勾选发送许可时，409 提示不得误提 Codex
        gateway = OuterCanary.__new__(OuterCanary)
        pure_agy_roles = {
            r: {"runtime": "antigravity-cli", "model": "gemini-4-neon", "effort": "medium"}
            for r in ("intake", "acceptance", "coordinator", "lead", "advisor", "design_advisor", "implementer", "reviewer")
        }
        payload, status = gateway.post(Response(), "/api/tasks", {
            "workflow": "outer", "name": "纯 AGY 缺许可", "goal": "验证提示文案",
            "request_id": REQUEST_ID, "team_roles": pure_agy_roles,
        })
        self.assertEqual(status, 409)
        self.assertIn("Google Antigravity", payload["error"])
        self.assertNotIn("Codex", payload["error"])


class Response:
    def json_response(self, result, status):
        return result, status


if __name__ == "__main__":
    unittest.main()
