"""验证正式灰度的本机边界。"""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from formal_outer_canary import (
    FIXTURE, PREFIX, SYNTHETIC_ORDER, TEAM_FIXTURE, TEAM_ORDER, OuterCanary, valid_command, valid_custom_order,
)
from formal_outer_canary_wire import client_ticket, request_nonce, response_proof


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
        request = dict(VERSION, intent="continue", text="增加附录", candidate="b"*32,
                       artifact_sha256="c"*64, allow_model_input=True)
        self.assertTrue(valid_command("submit", request))
        for invalid in ({k:v for k,v in request.items() if k!="candidate"},
                        dict(request, question_id="q-"+"1"*32), dict(request, allow_model_input=False),
                        dict(request, artifact_sha256="invalid"), dict(request,intent="change")):
            self.assertFalse(valid_command("submit", invalid))

    def test_custom_orders_use_exact_schema_and_limits(self):
        self.assertTrue(valid_custom_order(CUSTOM_ORDER))
        self.assertTrue(valid_custom_order(dict(CUSTOM_ORDER, team_review_mode="review_and_decide")))
        teams = {"implementer":{"runtime":"codex-app-server", "model":"gpt-6.2-astra", "effort":"high"}}
        self.assertTrue(valid_custom_order(dict(CUSTOM_ORDER, team_roles=teams)))
        self.assertFalse(valid_custom_order(dict(CUSTOM_ORDER, team_roles={"lead":{"executable":"/bin/sh"}})))
        self.assertFalse(valid_custom_order(dict(CUSTOM_ORDER, team_roles={"lead":None})))
        self.assertTrue(valid_custom_order(dict(CUSTOM_ORDER, goal="目" * 6000, acceptance="好" * 4000)))
        for invalid in (dict(CUSTOM_ORDER, goal=" \n"), dict(CUSTOM_ORDER, goal="目" * 6001),
                        dict(CUSTOM_ORDER, name="a" * 81), dict(CUSTOM_ORDER, acceptance="a" * 4001),
                        dict(CUSTOM_ORDER, goal="\ud800"), dict(CUSTOM_ORDER, goal="x\0y"),
                        dict(CUSTOM_ORDER, goal="\x01" * 6000, acceptance="\x01" * 4000),
                        dict(CUSTOM_ORDER, request_id=TEAM_ORDER["request_id"]),
                        dict(CUSTOM_ORDER, request_id="not-a-valid-uuid"),
                        dict(CUSTOM_ORDER, team_review_mode="custom"), dict(CUSTOM_ORDER, allow_model_input=1),
                        dict(CUSTOM_ORDER, original_file="/local/file"), dict(CUSTOM_ORDER, cwd="/local/folder")):
            with self.subTest(field_changes=[key for key, value in invalid.items() if CUSTOM_ORDER.get(key) != value], changed_lengths=[len(v) for v in invalid.values() if isinstance(v, str)]):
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
        module = Path(__file__).with_name("formal_home_goal_queue.js").resolve().as_uri()
        presentation = Path(__file__).resolve().parents[1] / "网页工作台/task_presentation.js"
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
        """, module, presentation.as_uri()], check=True)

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
        for versions in ({"goal_revision":0,"acceptance_revision":0},
                         {"goal_revision":1,"acceptance_revision":0}):
            legacy = dict(VERSION, **versions)
            for command in ("pause","resume","stop"):
                with self.subTest(command=command, versions=versions):
                    self.assertTrue(valid_command(command, VERSION))
                    self.assertTrue(valid_command(command, legacy))
                    self.assertFalse(valid_command(command, dict(legacy, revision=0)))
                    self.assertFalse(valid_command(command, dict(legacy, goal_revision=False)))
                    self.assertFalse(valid_command(command, dict(legacy, acceptance_revision=-1)))
            self.assertFalse(valid_command("approve", legacy))

    def test_followup_free_text_requires_fresh_explicit_consent(self):
        direction = dict(BINDING, question_id="b"*32, question_revision=1, candidate_digest="c"*64)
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

        articles = [dict(kind='article', id='old', revision='1'),dict(kind='article', id='current', revision='2')]
        stale = HTTPError('fixture',409,'已换版',{},None)
        fetch = Mock(side_effect=[stale, {'item':articles[1]}])
        require_readable_afr_article(fetch, articles)
        self.assertEqual(fetch.call_count,2)
        self.assertIn('id=current&revision=2',fetch.call_args.args[0])
        with self.assertRaisesRegex(RuntimeError,'没有可读取的固定版本'):
            require_readable_afr_article(Mock(side_effect=stale),articles)
        with self.assertRaisesRegex(RuntimeError,'固定版本无法读取'):
            require_readable_afr_article(Mock(return_value={'item':articles[0]}),articles[1:])
        with self.assertRaises(HTTPError):
            require_readable_afr_article(Mock(side_effect=HTTPError('fixture',503,'不可用',{},None)),articles)

    def test_proposal_request_uses_only_validated_direction_and_current_ticket(self):
        request = dict(VERSION, intent="proposal", direction_owner="owner", allow_model_input=True)
        self.assertTrue(valid_command("submit", request))
        self.assertTrue(valid_command("submit", dict(request, direction_owner="team")))
        for bad in (dict(request, direction_owner="other"), dict(request, text="必须上传"),
                    dict(request, revision=0), dict(request, allow_model_input=False),
                    dict(request, question_id="q-" + "a" * 32)):
            self.assertFalse(valid_command("submit", bad))
        self.assertFalse(valid_command("submit", {k:v for k,v in request.items() if k != "direction_owner"}))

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

    def test_prepare_formal_canary_defers_deep_link_init_past_home_queue_binding(self):
        script = (Path(__file__).with_name("prepare_formal_canary.py")).read_text(encoding="utf-8")
        queue_js = (Path(__file__).with_name("formal_home_goal_queue.js")).read_text(encoding="utf-8")
        self.assertIn("function initRoute()", queue_js)
        self.assertIn("homeQueue?.initRoute();", script)
        self.assertLess(script.index("const homeQueue = mountFormalGoalQueue"), script.index("homeQueue?.initRoute();"))
        self.assertIn("if (state) render();", script)
        self.assertIn("homeQueue.hasSearch?.()", script)
        self.assertIn("ensureTeamDefaultsReady", script)
        self.assertIn("teamProfile.reload()", script)
        self.assertIn("return 'cancelled';", queue_js)
        self.assertIn("status === 'failed'", queue_js)
        self.assertNotIn(".then(ok=>", queue_js)
        self.assertIn("cancelPendingNavigation", queue_js)
        self.assertIn("homeQueue?.cancelPendingNavigation?.()", script)
        self.assertIn("if (groups === null && hadSearch) onSearchChange?.();", queue_js)
        self.assertNotIn("response.json().catch(()=>({}))", script)
        self.assertIn("if (!hasTicket && !hasEvent)", script)
        self.assertIn("if (event.target !== teamConsent) clearPendingIfDraftChanged();", script)
        self.assertIn("expected_version:expectedVersion", script)
        self.assertIn("editorTeamVersion=incomingVer;", script)
        self.assertIn("if (source === 'defaultTeam' && (editorTeamVersion === null || !defaultTeamControl || !defaultTeamControl.isDirty()))", script)
        self.assertIn("incomingVer < savedTeamVersion", script)
        self.assertIn("modUrl.searchParams.set('retry', String(teamModuleAttempt));", script)
        self.assertIn("const loadTeamModule=()=>{", script)
        self.assertIn("error?.status === 409 && error?.payload?.conflict === true", script)
        self.assertIn("pendingTeamSubmit", script)
        self.assertIn("buildWorkbenchFallbackUrl", queue_js)
        self.assertIn("location.assign(fallbackUrl)", queue_js)

    def test_direct_deep_links_fallback_to_workbench_when_stage_import_fails(self):
        # 旧页面改写视图锚点后，工单章节仍可传给独立工作台。
        probe = r"""
import fs from 'node:fs';
import vm from 'node:vm';

const source = fs.readFileSync(process.argv[1], 'utf8');
const boot = fs.readFileSync(process.argv[2], 'utf8');
function runCase(search, hash, view='tasks') {
  let assigned = null;
  const makeEl = () => ({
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
  });
  const doc = {
    hidden: false,
    body: makeEl(),
    activeElement: null,
    createElement: () => makeEl(),
    getElementById: () => makeEl(),
    querySelector: () => makeEl(),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  const win = {
    addEventListener() {},
    scrollTo() {},
    location: { origin: 'http://127.0.0.1:8765', href: 'http://127.0.0.1:8765/' + search + hash, search, hash, assign(u) { assigned = u; } },
    history: { state: null, pushState() {}, replaceState(_state, _title, url) {
      Object.assign(win.location, { href: url.href, search: url.search, hash: url.hash });
    } },
    URL, URLSearchParams,
    MutationObserver: class { observe() {} },
    setInterval: () => 0,
    fetch: async () => ({ ok: false, status: 503 }),
    document: doc,
    HTMLElement: class {},
  };
  const ctx = vm.createContext({ ...win, window: win, location: win.location, history: win.history });
  vm.runInContext(boot, ctx);
  const afterBoot = new URL(win.location.href);
  // 与正式 app.js 一样，旧壳只保留已知的顶层页面锚点。
  const shellRoute = new URL(afterBoot.href);
  shellRoute.hash = view;
  win.history.replaceState(null, '', shellRoute);
  let importCalls = 0;
  // 模拟内嵌脚本模块加载失败（503）：移除 export 并将 dynamic import 替换为计数的拒绝 Promise。
  const patched = source
    .replace(/^export\s+/gm, '')
    .replace(/import\([^)]*\)/g, '(() => { __onImport(); return Promise.reject(new Error("503")); })()');
  ctx.__onImport = () => { importCalls += 1; };
  vm.runInContext(patched + '\n;globalThis.__mount = mountFormalGoalQueue;', ctx);
  const api = ctx.__mount(makeEl(), makeEl(), async () => {}, () => {}, {
    stageRoot: makeEl(),
    canaryRequest: async () => ({}),
  });
  api.initRoute();
  return new Promise(resolve => setTimeout(() => resolve({ assigned, importCalls, afterBoot }), 20));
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
"""
        res = subprocess.run(
            ["node", "--input-type=module", "-e", probe,
             str(Path(__file__).with_name("formal_home_goal_queue.js")),
             str(Path(__file__).with_name("formal_ticket_route.js"))],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("DEEP_LINK_FALLBACK_OK", res.stdout)

    def test_home_queue_clears_search_on_team_failure_and_cancels_stale_team_nav_on_ordinary_open(self):
        queue_js = (Path(__file__).with_name("formal_home_goal_queue.js")).read_text(encoding="utf-8")
        subprocess.run(["node", "--input-type=module", "-e", """
            import assert from 'node:assert/strict';
            import vm from 'node:vm';

            function makeEl(tag, id='', cls='') {
              const listeners = new Map();
              const el = {
                tagName: tag.toUpperCase(),
                id,
                className: cls,
                hidden: false,
                open: false,
                value: '',
                textContent: '',
                dataset: {},
                children: [],
                parentNode: null,
                isConnected: true,
                classList: {
                  _set: new Set(cls ? cls.split(/\\s+/) : []),
                  add(c){ this._set.add(c); },
                  remove(c){ this._set.delete(c); },
                  toggle(c, f){ if (f) this._set.add(c); else this._set.delete(c); },
                },
                attributes: new Map(),
                setAttribute(k, v){ this.attributes.set(k, String(v)); },
                removeAttribute(k){ this.attributes.delete(k); },
                append(...nodes){
                  for (const n of nodes) { if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } }
                },
                replaceChildren(...nodes){ this.children = []; this.append(...nodes); },
                addEventListener(type, fn){ (listeners.get(type) || listeners.set(type, []).get(type)).push(fn); },
                dispatch(type, ev={}){
                  for (const fn of (listeners.get(type) || [])) fn({target: this, button: 0, preventDefault(){}, ...ev});
                },
                querySelector(sel){ return this.querySelectorAll(sel)[0] || null; },
                querySelectorAll(sel){
                  const out = [];
                  const match = (n) => {
                    if (sel === 'h2') return n.tagName === 'H2';
                    if (sel === 'ul') return n.tagName === 'UL';
                    if (sel === 'button') return n.tagName === 'BUTTON';
                    if (sel === 'summary') return n.tagName === 'SUMMARY';
                    if (sel === 'nav') return n.tagName === 'NAV';
                    if (sel === 'a') return n.tagName === 'A';
                    if (sel === '.goal-count') return n.classList._set.has('goal-count');
                    if (sel === '.desk-more-decisions') return n.classList._set.has('desk-more-decisions');
                    if (sel === '.goal-empty') return n.classList._set.has('goal-empty');
                    if (sel === '.goal-home-groups') return n.classList._set.has('goal-home-groups');
                    if (sel === '[role=status]') return n.attributes.get('role') === 'status';
                    if (sel === '[data-desk-list]') return 'deskList' in n.dataset;
                    if (sel === '[data-home-key]') return 'homeKey' in n.dataset;
                    if (sel === '.is-decision') return n.classList._set.has('is-decision');
                    return false;
                  };
                  const walk = (n) => {
                    for (const c of n.children) {
                      if (match(c)) out.push(c);
                      walk(c);
                    }
                  };
                  walk(this);
                  return out;
                },
                closest(sel){
                  let cur = this;
                  while (cur) {
                    if (sel === '.view-panel' && cur.classList._set.has('view-panel')) return cur;
                    if (sel === '[hidden]' && cur.hidden) return cur;
                    cur = cur.parentNode;
                  }
                  return null;
                },
                contains(node){
                  let cur = node;
                  while (cur) { if (cur === this) return true; cur = cur.parentNode; }
                  return false;
                },
                focus(){},
                scrollIntoView(){},
              };
              return el;
            }

            const byId = new Map();
            const reg = (el) => { if (el.id) byId.set(el.id, el); return el; };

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
            const stageRoot = reg(makeEl('section', 'formal-goal-stage'));
            stageRoot.hidden = true;
            const listSwitch = reg(makeEl('nav', 'desk-order-switch'));
            const btnTeam = makeEl('button'); btnTeam.dataset.deskList = 'team';
            const btnOrd = makeEl('button'); btnOrd.dataset.deskList = 'ordinary';
            const homeSearch = reg(makeEl('input', 'desk-home-search'));
            const ledgerLink = reg(makeEl('a', 'desk-open-ledger'));
            listSwitch.append(btnTeam, btnOrd, homeSearch, ledgerLink);
            taskView.append(decisions, listSwitch, root, stageRoot);

            const approvals = reg(makeEl('section', 'formal-goal-approvals'));
            const appStatus = makeEl('p'); appStatus.setAttribute('role', 'status');
            approvals.append(makeEl('a'), appStatus);
            approvalView.append(approvals);
            reg(makeEl('p', 'formal-home-ordinary-status'));
            const codexStatus = reg(makeEl('p', 'formal-home-codex-status'));
            const teamReceipt = reg(makeEl('p', 'formal-home-team-receipt'));

            let draftsShouldFail = false;
            const docListeners = new Map();
            const context = {
              URL, URLSearchParams, setInterval: () => 0, requestAnimationFrame: fn => fn(),
              matchMedia: () => ({matches: true}),
              HTMLElement: Object,
              location: {origin: 'http://127.0.0.1:8765', href: 'http://127.0.0.1:8765/#tasks', hash: '#tasks', search: '', assign(){}},
              history: {state: null, replaceState(){}},
              MutationObserver: class { observe(){} },
              window: {addEventListener(){}, scrollTo(){}},
              document: {
                hidden: false,
                activeElement: null,
                getElementById: id => byId.get(id) || null,
                querySelector: () => null,
                createElement: tag => makeEl(tag),
                createTextNode: text => Object.assign(makeEl('text'), {textContent:text}),
                addEventListener(type, fn){ (docListeners.get(type) || docListeners.set(type, []).get(type)).push(fn); },
              },
              fetch: async () => {
                if (draftsShouldFail) throw new Error('network down');
                return {ok: true, status: 200, json: async () => ({enabled: true, goal_team_enabled: true, drafts: []})};
              },
              navigate(){},
            };

            const source = process.argv[1].replace(/^export\\s+/gm, '') + '\\n;mountFormalGoalQueue;';
            const mount = vm.runInNewContext(source, context);

            let searchChangedCount = 0;
            let openedOrdinary = [];
            let clearOrdinaryCalled = 0;
            const api = mount(decisions, root, async () => {}, (id, panel, anchor) => {
              openedOrdinary.push([id, panel, anchor]);
            }, {
              stageRoot,
              canaryRequest: async () => ({}),
              onSearchChange: () => { searchChangedCount++; },
              clearOrdinaryFocus: () => { clearOrdinaryCalled++; },
            });

            // 1) 普通工单待办存在，用户输入筛选词后，团队接口失败（隐藏 listSwitch）必须清空筛选并重绘普通队列！
            api.setOrdinary([
              {key:'ordinary:t1', id:'t1', title:'甲工单', station:'decision', label:'待审批', reason:'需确认', action:'查看原单审批', panel:'plan', anchor:'approval'},
            ]);
            const ordTasks = [{id:'t2', name:'乙工单'}, {id:'t3', name:'丙工单'}];
            homeSearch.value = '乙';
            homeSearch.dispatch('input');
            assert.equal(api.hasSearch(), true);
            assert.deepEqual(api.filterOrdinary(ordTasks).map(t => t.id), ['t2']);

            api.notifyDeferredResult({ticket_id: 'wb-registered'});
            draftsShouldFail = true;
            const beforeCount = searchChangedCount;
            decisions.querySelector('button').dispatch('click');
            await new Promise(r => setTimeout(r, 20));
            assert.equal(listSwitch.hidden, true);
            assert.equal(api.hasSearch(), false);
            assert.equal(homeSearch.value, '');
            assert.ok(searchChangedCount > beforeCount);
            assert.deepEqual(api.filterOrdinary(ordTasks).map(t => t.id), ['t2', 't3']);
            assert.match(codexStatus.textContent, /暂无法核对/);
            assert.equal(teamReceipt.querySelector('a').href, 'http://127.0.0.1:8765/workbench?goal=wb-registered');

            // 2) 打开团队工单簿仍在异步加载时，用户点击普通工单待办 -> 取消较早团队导航，不覆盖普通工单！
            const pendingLedger = api.openTeamLedger('');
            const ordBtn = decisions.querySelector('ul').children[0].querySelector('button');
            assert.ok(ordBtn, 'ordinary decision button should exist');
            ordBtn.dispatch('click');
            assert.deepEqual(openedOrdinary, [['t1', 'plan', 'approval']]);
            const ledgerResult = await pendingLedger;
            assert.equal(ledgerResult, 'cancelled');
            assert.equal(stageRoot.hidden, true);
            assert.equal(clearOrdinaryCalled, 0);

            // 3) 打开团队工单簿仍在异步加载时，用户切换至「普通工单」列表 -> 同样取消迟到的团队导航！
            const pendingLedger2 = api.openTeamLedger('');
            btnOrd.dispatch('click');
            assert.equal(taskView.dataset.deskList, 'ordinary');
            const ledgerResult2 = await pendingLedger2;
            assert.equal(ledgerResult2, 'cancelled');
            assert.equal(stageRoot.hidden, true);
        """, queue_js], check=True)

    def test_stage_retries_goal_team_import_and_nav_summary_fallback_to_workbench(self):
        queue_js = (Path(__file__).with_name("formal_home_goal_queue.js")).read_text(encoding="utf-8")
        # 1) 静态与行为验证：首页队列与内嵌工单簿共用 loadGoalTeamModule，首载失败后通过 ?retry=1 恢复；持续失败时侧栏与概览入口回退到保留筛选条件的 /workbench 链接。
        self.assertIn("loadGoalTeamModule()", queue_js)
        self.assertNotIn("import('/outer-canary/goal_team.js')", queue_js)
        probe = r"""
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const rawSource = fs.readFileSync(process.argv[1], 'utf8');
// 将动态 import(...) 替换为可控桩 __dynamicImport(...)，模拟浏览器对失败模块 URL 的永久缓存行为。
const instrumented = rawSource
  .replace(/^export\s+/gm, '')
  .replace(/\bimport\s*\(/g, '__dynamicImport(')
  + '\n;mountFormalGoalQueue;';

function runCase({failAttempts}) {
  function makeEl(tag, id='', cls='') {
    const listeners = new Map();
    return {
      tagName: tag.toUpperCase(), id, className: cls, hidden: false, open: false, value: '', textContent: '',
      dataset: {}, children: [], parentNode: null, isConnected: true, href: '',
      classList: { _s: new Set(cls ? cls.split(/\s+/) : []), add(c){this._s.add(c);}, remove(c){this._s.delete(c);}, toggle(c,f){f?this._s.add(c):this._s.delete(c);} },
      setAttribute(){}, removeAttribute(){},
      append(...nodes){ for (const n of nodes) if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } },
      replaceChildren(...nodes){ this.children = []; this.append(...nodes); },
      addEventListener(t, fn){ (listeners.get(t) || listeners.set(t, []).get(t)).push(fn); },
      dispatch(t, ev={}){ for (const fn of (listeners.get(t) || [])) fn({target: this, button: 0, preventDefault(){}, ...ev}); },
      querySelector(sel){ return this.querySelectorAll(sel)[0] || null; },
      querySelectorAll(sel){
        const out = [];
        const match = (n) => (
          (sel === 'h2' && n.tagName === 'H2') || (sel === 'ul' && n.tagName === 'UL') ||
          (sel === 'button' && n.tagName === 'BUTTON') || (sel === 'summary' && n.tagName === 'SUMMARY') ||
          (sel === 'nav' && n.tagName === 'NAV') || (sel === 'a' && n.tagName === 'A') ||
          (sel === '.goal-count' && n.classList._s.has('goal-count')) ||
          (sel === '.desk-more-decisions' && n.classList._s.has('desk-more-decisions')) ||
          (sel === '.goal-empty' && n.classList._s.has('goal-empty')) ||
          (sel === '.goal-home-groups' && n.classList._s.has('goal-home-groups')) ||
          (sel === '[role=status]' && n.id === 'approval-status') ||
          (sel === '[data-desk-list]' && 'deskList' in n.dataset) ||
          (sel === '.is-decision' && n.classList._s.has('is-decision'))
        );
        const walk = (n) => { for (const c of n.children) { if (match(c)) out.push(c); walk(c); } };
        walk(this);
        return out;
      },
      closest(sel){
        let cur = this;
        while (cur) {
          if (sel === '.view-panel' && cur.classList._s.has('view-panel')) return cur;
          if (sel === '[data-summary-action]' && 'summaryAction' in cur.dataset) return cur;
          if (sel === '[hidden]' && cur.hidden) return cur;
          cur = cur.parentNode;
        }
        return null;
      },
      contains(n){ let c=n; while(c){ if(c===this) return true; c=c.parentNode; } return false; },
      focus(){}, scrollIntoView(){},
    };
  }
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
  const stageRoot = reg(makeEl('section', 'formal-goal-stage'));
  stageRoot.hidden = true;
  const listSwitch = reg(makeEl('nav', 'desk-order-switch'));
  const btnTeam = makeEl('button'); btnTeam.dataset.deskList = 'team';
  const ledgerLink = reg(makeEl('a', 'desk-open-ledger')); ledgerLink.href = 'http://127.0.0.1:8765/workbench';
  listSwitch.append(btnTeam, ledgerLink);
  const navLedger = reg(makeEl('button', 'nav-team-ledger'));
  const summaryStrip = reg(makeEl('div', 'desk-summary-strip'));
  const pillDecision = makeEl('button', '', 'is-decision'); pillDecision.dataset.summaryAction = 'decision';
  const pillFlight = makeEl('button'); pillFlight.dataset.summaryAction = 'flight';
  summaryStrip.append(pillDecision, pillFlight);
  taskView.append(summaryStrip, decisions, listSwitch, root, stageRoot);
  const approvals = reg(makeEl('section', 'formal-goal-approvals'));
  approvals.append(makeEl('a'), makeEl('p', 'approval-status'));
  approvalView.append(approvals);
  reg(makeEl('p', 'formal-home-ordinary-status'));
  reg(makeEl('p', 'formal-home-codex-status'));

  const assigned = [];
  const importedUrls = [];
  const failedUrlCache = new Set();
  const openedStations = [];
  let goalAttempts = 0;

  const ctx = {
    URL, URLSearchParams, setInterval: () => 0, requestAnimationFrame: fn => fn(),
    matchMedia: () => ({matches: true}), HTMLElement: Object,
    location: { origin: 'http://127.0.0.1:8765', href: 'http://127.0.0.1:8765/#tasks', hash: '#tasks', search: '', assign(u){ assigned.push(String(u)); } },
    history: { state: null, replaceState(){} },
    MutationObserver: class { observe(){} },
    window: { addEventListener(){}, scrollTo(){} },
    document: {
      hidden: false, activeElement: null,
      getElementById: id => byId.get(id) || null,
      querySelector: () => null,
      createElement: tag => makeEl(tag),
      addEventListener(){},
    },
    fetch: async () => ({ ok: true, status: 200, json: async () => ({ enabled: true, goal_team_enabled: true, drafts: [] }) }),
    navigate(){},
    __dynamicImport: async (spec) => {
      importedUrls.push(spec);
      if (failedUrlCache.has(spec)) throw new Error('cached module failure: ' + spec);
      if (spec.includes('goal_team.js')) {
        goalAttempts++;
        if (goalAttempts <= failAttempts) {
          failedUrlCache.add(spec);
          throw new Error('transient import error');
        }
        return {
          projectGoalRow: r => r,
          sortQueue: r => r,
          mountGoalTeam: () => ({
            applyInitialData(){},
            open(){},
            openLedger(station){ openedStations.push(station); },
            register(){},
            closeToHome(){},
            refresh(){},
          }),
        };
      }
      return {};
    },
  };
  const mount = vm.runInNewContext(instrumented, ctx);
  const api = mount(decisions, root, async () => {}, () => {}, { stageRoot, canaryRequest: async () => ({}) });
  return { api, navLedger, pillDecision, pillFlight, summaryStrip, stageRoot, assigned, importedUrls, openedStations };
}

// 场景 A：首次加载失败（原始 URL 被浏览器永久缓存为失败），再次点侧栏「团队工单簿」必须带 ?retry=1 恢复并打开内嵌工单簿！
const caseA = runCase({ failAttempts: 1 });
caseA.navLedger.dispatch('click');
await new Promise(r => setTimeout(r, 20));
assert.equal(caseA.assigned.length, 1);
assert.equal(caseA.assigned[0], 'http://127.0.0.1:8765/workbench');
caseA.navLedger.dispatch('click');
await new Promise(r => setTimeout(r, 20));
assert.deepEqual(caseA.openedStations, ['']);
assert.equal(caseA.stageRoot.hidden, false);
assert.ok(caseA.importedUrls.some(u => u.includes('goal_team.js?retry=1')), 'expected ?retry=1 import: ' + caseA.importedUrls);

// 场景 B：持续加载失败时，侧栏与概览统计按钮均应回退到保留 station 参数的 /workbench 链接！
const caseB = runCase({ failAttempts: 99 });
caseB.navLedger.dispatch('click');
await new Promise(r => setTimeout(r, 20));
caseB.summaryStrip.dispatch('click', { target: caseB.pillFlight });
await new Promise(r => setTimeout(r, 20));
caseB.summaryStrip.dispatch('click', { target: caseB.pillDecision });
await new Promise(r => setTimeout(r, 20));
assert.deepEqual(caseB.assigned, [
  'http://127.0.0.1:8765/workbench',
  'http://127.0.0.1:8765/workbench?station=flight',
  'http://127.0.0.1:8765/workbench?station=decision',
]);
console.log('RETRY_AND_FALLBACK_OK');
"""
        import subprocess
        res = subprocess.run(
            ["node", "--input-type=module", "-e", probe, str(Path(__file__).with_name("formal_home_goal_queue.js"))],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("RETRY_AND_FALLBACK_OK", res.stdout)

    def test_delayed_save_receipt_does_not_downgrade_newer_team_defaults(self):
        script = (Path(__file__).with_name("prepare_formal_canary.py")).read_text(encoding="utf-8")
        # 确认 GET、保存回执与 409 冲突回执共用 applyAuthoritativeDefaults 单调版本守卫
        self.assertIn("const applyAuthoritativeDefaults=(serverDefaults, rawVer", script)
        self.assertIn("{mode:'save', authoritative:true}", script)
        self.assertIn("{mode:'conflict', authoritative:true}", script)
        self.assertIn("{mode:'get', authoritative, source}", script)

        # 提取 applyAuthoritativeDefaults 逻辑在 Node 中直接演练「保存 v2 延迟到达晚于 GET v3」竞态
        start = script.index("const applyAuthoritativeDefaults=")
        end = script.index("const adoptServerDefaults=", start)
        helper_src = script[start:end]
        probe = r"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

const v2 = { lead: { runtime: 'codex-cli', model: 'gpt-6.2-sol' } };
const v3 = { lead: { runtime: 'antigravity-cli', model: 'gemini-2.5-pro' } };

const appliedHistory = [];
const storage = new Map();
const consentLabel = { textContent: '' };
const teamConsent = { checked: false };
const teamUsesGoogle = choices => Object.values(choices || {}).some(c => c?.runtime === 'antigravity-cli');

const ctx = {
  teamDefaultsState: 'loading',
  useSystemDefaultFallback: false,
  useSystemDefaultInput: { checked: false },
  teamConsent,
  savedTeamVersion: null,
  editorTeamVersion: null,
  pendingConflictVersion: null,
  pendingConflictSummary: '',
  savedTeamRoles: null,
  teamCatalogue: null,
  pendingTeamSubmit: null,
  teamProfileKey: 'autoloop.team.test',
  localStorage: {
    setItem(k, v){ storage.set(k, v); },
    removeItem(k){ storage.delete(k); },
  },
  defaultTeamControl: { isDirty: () => false },
  teamProfile: { isDirty: () => false, apply(v){ appliedHistory.push(v); } },
  node: sel => sel === '#task-dialog' ? { open: true } : null,
  summarizeTeamFn: choices => ({ detail: teamUsesGoogle(choices) ? 'Google Antigravity' : 'Codex' }),
  syncConsentRecipient() {
    const title = '发送给 ' + (teamUsesGoogle(ctx.savedTeamRoles) ? 'Codex 和 Google Antigravity' : 'Codex');
    if (consentLabel.textContent !== title) {
      teamConsent.checked = false;
      consentLabel.textContent = title;
    }
  },
  syncTeamSummary() {},
};

const fn = vm.runInNewContext(process.argv[1] + '\n;applyAuthoritativeDefaults;', ctx);
// 1) GET 读到版本 3（使用 Google Antigravity），用户勾选发送许可
fn(v3, 3, { mode: 'get', authoritative: true });
assert.equal(ctx.savedTeamVersion, 3);
assert.deepEqual(ctx.savedTeamRoles, v3);
teamConsent.checked = true;

// 2) 同一页面早先发出的保存请求写入版本 2（仅 Codex）的回执延迟到达 -> 不得回退预览、缓存或清空许可勾选！
const saveRes = fn(v2, 2, { mode: 'save', authoritative: true });
assert.equal(saveRes.stale, true);
assert.equal(ctx.savedTeamVersion, 3);
assert.deepEqual(ctx.savedTeamRoles, v3);
assert.equal(JSON.parse(storage.get('autoloop.team.test')).lead.runtime, 'antigravity-cli');
assert.equal(appliedHistory.length, 0);
assert.equal(teamConsent.checked, true);
assert.equal(ctx.editorTeamVersion, 2);
assert.equal(ctx.pendingConflictVersion, 3);

// 3) 延迟到达的旧版本 409 冲突回执同样不得回退已确认的版本 3
const conflictRes = fn(v2, 2, { mode: 'conflict', authoritative: true });
assert.equal(conflictRes.stale, true);
assert.equal(ctx.savedTeamVersion, 3);
assert.deepEqual(ctx.savedTeamRoles, v3);
assert.equal(ctx.pendingConflictVersion, 3);
assert.equal(teamConsent.checked, true);

// 4) 建单控件（source='teamProfile'）读到更新版本 4 时，不得推进尚未刷新完成的默认编辑器版本号；仅 defaultTeam 自身完成加载后才推进
ctx.editorTeamVersion = 1;
ctx.pendingConflictVersion = null;
fn(v3, 4, { mode: 'get', authoritative: true, source: 'teamProfile' });
assert.equal(ctx.savedTeamVersion, 4);
assert.equal(ctx.editorTeamVersion, 1, 'teamProfile GET must NOT advance defaultTeam editorTeamVersion');
fn(v3, 4, { mode: 'get', authoritative: true, source: 'defaultTeam' });
assert.equal(ctx.editorTeamVersion, 4, 'defaultTeam own GET updates editorTeamVersion once applied');

// 5) 新建弹窗已关闭（open:false）但本单分工有未保存修改（teamProfile.isDirty()===true）时，收到 409 冲突或保存回执不得覆盖本单分工
ctx.node = sel => sel === '#task-dialog' ? { open: false } : null;
ctx.teamProfile = { isDirty: () => true, apply(v) { appliedHistory.push(v); } };
const beforeApplyCount = appliedHistory.length;
const v5 = { lead: { runtime: 'codex-cli', model: 'gpt-6.2-astra' } };
fn(v5, 5, { mode: 'conflict', authoritative: true });
assert.equal(ctx.savedTeamVersion, 5);
assert.deepEqual(ctx.savedTeamRoles, v5);
assert.equal(appliedHistory.length, beforeApplyCount, 'closed modal with dirty per-ticket teamProfile must NOT be overwritten on 409 conflict');

// 6) 默认小队处于待迁移或保存中（defaultTeamControl.isDirty()===true）时，GET/409 不得改写本机 localStorage 待迁移缓存
const legacyLocal = { implementer: { runtime: 'codex-cli', model: 'gpt-6.2-astra' } };
storage.set('autoloop.team.test', JSON.stringify(legacyLocal));
ctx.defaultTeamControl = { isDirty: () => true };
fn(v5, 6, { mode: 'get', authoritative: true, source: 'teamProfile' });
assert.deepEqual(JSON.parse(storage.get('autoloop.team.test')), legacyLocal, 'in-flight/unsynced migration must preserve localStorage cache');

// 7) 旧版浏览器待迁移配置首次加载 defaultTeam（editorTeamVersion===null 且 isDirty()===true）仍须初始化 editorTeamVersion=0 以便点击保存迁移；后续刷新则保持原版本 0
ctx.savedTeamVersion = null;
ctx.editorTeamVersion = null;
ctx.pendingConflictVersion = null;
ctx.defaultTeamControl = { isDirty: () => true };
fn(null, 0, { mode: 'get', authoritative: false, source: 'defaultTeam' });
assert.equal(ctx.editorTeamVersion, 0, 'initial defaultTeam load must bind editorTeamVersion=0 even for unmigrated local config');
fn(v5, 1, { mode: 'get', authoritative: true, source: 'defaultTeam' });
assert.equal(ctx.editorTeamVersion, 0, 'subsequent reload while dirty must keep editorTeamVersion=0 for 409 CAS');
console.log('DELAYED_SAVE_RACE_OK');
"""
        import subprocess
        res = subprocess.run(["node", "--input-type=module", "-e", probe, helper_src], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("DELAYED_SAVE_RACE_OK", res.stdout)

    def test_team_options_failure_supports_explicit_system_default_fallback_and_retry_sync(self):
        import subprocess
        # 验证 prepare_formal_canary.py 完整包含系统默认回退控件、重新同步入口、以及提交路径的回退守卫
        script = (Path(__file__).with_name("prepare_formal_canary.py")).read_text(encoding="utf-8")
        compile(script, "prepare_formal_canary.py", "exec")
        self.assertIn('id="outer-team-fallback-box"', script)
        self.assertIn('id="outer-team-use-system-default"', script)
        self.assertIn('id="outer-team-retry-sync"', script)
        self.assertIn("const explicitSystemDefault = Boolean(useSystemDefaultFallback && !teamProfile?.isDirty());", script)
        self.assertIn("const choices = explicitSystemDefault ? null : (teamProfile ? teamProfile.choices() : savedTeamRoles);", script)
        self.assertIn("本单使用系统 Codex 默认分工", script)
        self.assertIn("重新同步本机默认小队", script)

        start = script.index("  const syncTeamSummary=()=>{")
        end = script.index("  teamSummaryEdit?.addEventListener", start)
        ui_src = script[start:end]
        submit_start = script.index("          const submitVersion = formEditVersion;")
        submit_end = script.index("          pendingTeamSubmit = JSON.parse(JSON.stringify(body));", submit_start)
        submit_src = script[submit_start:submit_end]
        probe = r"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

function makeEl() {
  const listeners = new Map();
  return {
    hidden: true, checked: false, disabled: false, textContent: '', value: '',
    addEventListener(t, fn){ (listeners.get(t) || listeners.set(t, []).get(t)).push(fn); },
    async dispatch(t){ for (const fn of (listeners.get(t) || [])) await fn({target: this}); },
  };
}

const teamSummaryBar = makeEl();
const teamSummaryTitle = makeEl();
const teamSummaryDetail = makeEl();
const teamFallbackBox = makeEl();
const useSystemDefaultInput = makeEl();
const retrySyncBtn = makeEl();
const teamMode = makeEl(); teamMode.checked = true;
const teamConsent = makeEl(); teamConsent.checked = true;
const consentLabel = makeEl(); consentLabel.textContent = '允许把本单填写的名称、目标和完成标准发送给 Codex 和 Google Antigravity';
const intakeStatus = makeEl();
const reviewMode = makeEl(); reviewMode.value = '';

let syncResult = false;
let clearedPending = 0;
const staleGoogleRoles = { executor: { runtime: 'antigravity-cli', model: 'gemini-4-hydrogen' } };

const ctx = {
  teamSummaryBar, teamSummaryTitle, teamSummaryDetail, teamFallbackBox,
  useSystemDefaultInput, retrySyncBtn, teamMode, teamConsent, intakeStatus,
  consent: teamConsent,
  teamProfile: null,
  savedTeamRoles: staleGoogleRoles,
  pendingTeamSubmit: null,
  teamCatalogue: null,
  summarizeTeamFn: null,
  teamDefaultsState: 'error',
  useSystemDefaultFallback: false,
  formEditVersion: 0,
  requestId: null,
  crypto: { randomUUID: () => 'req-uuid-1' },
  form: { elements: { name: { value: '测试单' }, goal: { value: '完成任务' }, acceptance: { value: '' } } },
  reviewModeSummary: { '': '简单直接做，复杂再比较' },
  teamUsesGoogle: choices => Object.values(choices || {}).some(c => c?.runtime === 'antigravity-cli'),
  effectiveTeamChoices() {
    if (ctx.useSystemDefaultFallback && !ctx.teamProfile?.isDirty()) return null;
    return ctx.teamProfile ? ctx.teamProfile.choices() : ctx.savedTeamRoles;
  },
  clearPendingIfDraftChanged() { clearedPending += 1; },
  node: sel => sel === '#outer-team-review-mode' ? reviewMode : sel === '#outer-team-consent-label' ? consentLabel : null,
  ensureTeamDefaultsReady: async () => {
    if (!syncResult) { ctx.teamDefaultsState = 'error'; return false; }
    ctx.teamDefaultsState = 'ready';
    return true;
  },
};

vm.runInNewContext(
  process.argv[1] + '\n;this.syncTeamSummary=syncTeamSummary;this.syncConsentRecipient=syncConsentRecipient;'
  + '\nthis.buildBody=async()=>{ let body;\n' + process.argv[2] + '\nreturn body; };',
  ctx,
);

// 1) 目录读取失败且未勾选系统默认时：展示回退选项，直接提交被拦截并提示勾选或重试
ctx.syncTeamSummary();
assert.equal(teamFallbackBox.hidden, false);
assert.match(teamSummaryTitle.textContent, /暂未读取/);
await assert.rejects(() => ctx.buildBody(), /本单使用系统 Codex 默认分工/);

// 2) 勾选「本单使用系统 Codex 默认分工」：强制清空发送许可、资料接收方切回 Codex、忽略旧 localStorage Google 配置
useSystemDefaultInput.checked = true;
await useSystemDefaultInput.dispatch('change');
assert.equal(ctx.useSystemDefaultFallback, true);
assert.equal(teamConsent.checked, false);
assert.equal(consentLabel.textContent, '允许把本单填写的名称、目标和完成标准发送给 Codex');
assert.equal(ctx.effectiveTeamChoices(), null);
assert.match(teamSummaryTitle.textContent, /系统 Codex 默认分工/);
assert.ok(clearedPending >= 1);

// 3) 未重新勾选发送许可时仍拦截；重新勾选后按系统 Codex 默认路径提交（不附带 team_roles 与 allow_antigravity_input）
await assert.rejects(() => ctx.buildBody(), /重新核对资料接收方并勾选发送许可/);
teamConsent.checked = true;
const submittedBody = await ctx.buildBody();
assert.equal(submittedBody.workflow, 'outer');
assert.equal(submittedBody.allow_model_input, true);
assert.equal('team_roles' in submittedBody, false);
assert.equal('allow_antigravity_input' in submittedBody, false);

// 4) 存在未确认冻结请求时，点击「重新同步本机默认小队」必须保留原冻结载荷、接收方与请求编号，不得调用 clearPendingIfDraftChanged
ctx.pendingTeamSubmit = submittedBody;
teamConsent.checked = true;
syncResult = true;
const clearedBeforePendingRetry = clearedPending;
await retrySyncBtn.dispatch('click');
assert.equal(ctx.pendingTeamSubmit, submittedBody);
assert.equal(clearedPending, clearedBeforePendingRetry);
assert.equal(teamConsent.checked, true);
assert.equal(consentLabel.textContent, '允许把本单填写的名称、目标和完成标准发送给 Codex');
assert.match(intakeStatus.textContent, /原分工、接收方与请求编号已保留/);

// 5) 放弃未确认冻结请求后，点击「重新同步本机默认小队」且服务端恢复：退出回退并再次要求重确认发送许可
ctx.pendingTeamSubmit = null;
await retrySyncBtn.dispatch('click');
assert.equal(ctx.useSystemDefaultFallback, false);
assert.equal(useSystemDefaultInput.checked, false);
assert.equal(teamFallbackBox.hidden, true);
assert.equal(teamConsent.checked, false);
assert.equal(consentLabel.textContent, '允许把本单填写的名称、目标和完成标准发送给 Codex 和 Google Antigravity');
console.log('SYSTEM_DEFAULT_FALLBACK_OK');
"""
        res = subprocess.run(["node", "--input-type=module", "-e", probe, ui_src, submit_src], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("SYSTEM_DEFAULT_FALLBACK_OK", res.stdout)

        # 同时核验独立工作台（网页工作台/index.html 与 app.js）也提供显式系统默认回退与重新同步入口且语法合法
        board_dir = Path(__file__).resolve().parents[1] / "网页工作台"
        app_js = (board_dir / "app.js").read_text(encoding="utf-8")
        index_html = (board_dir / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="router-team-fallback"', index_html)
        self.assertIn('id="router-use-system-default"', index_html)
        self.assertIn('id="router-retry-team-sync"', index_html)
        self.assertIn("const explicitSystemDefault=Boolean(useSystemDefaultFallback && !teamProfile?.isDirty());", app_js)
        self.assertIn("const choices=explicitSystemDefault ? null : teamProfile?.choices();", app_js)
        self.assertIn("async function renderDegradedGoalView(outer)", app_js)
        self.assertIn("let beforeDigest='invalid';", app_js)
        self.assertIn("const postFormVersion=formVersion;", app_js)
        self.assertIn("function clearFrozenAndResetFallback()", app_js)
        self.assertIn("if (newRequestBtn) newRequestBtn.hidden = !pendingTeamSubmit || working;", script)
        self.assertIn("if (mySubmitGen !== submitGeneration) return;", script)
        self.assertIn("const postEditVersion = formEditVersion;", script)
        self.assertIn(".replace(\"'/api/outer/\", \"'/api/outer-canary/\")", script)
        chk_app = subprocess.run(["node", "--check", str(board_dir / "app.js")], capture_output=True, text=True, check=False)
        self.assertEqual(chk_app.returncode, 0, chk_app.stderr)

        # 验证正式灰度生成器 build_canary_workbench_app 对目标版 app.js 的真实构建通过且语法合法
        import prepare_formal_canary
        import tempfile
        rewritten_app = prepare_formal_canary.build_canary_workbench_app(app_js)
        self.assertIn("const ALLOW_PLAIN_CREATION=false;", rewritten_app)
        self.assertIn("'/api/outer-canary/get'", rewritten_app)
        self.assertIn("'/api/outer-canary/event'", rewritten_app)
        self.assertNotIn("'/api/outer/get'", rewritten_app)
        self.assertNotIn("'/api/outer/event'", rewritten_app)
        self.assertIn("if (newParam === 'plain' && teamMode)", script)
        with tempfile.TemporaryDirectory() as tmp_app_dir:
            gen_app = Path(tmp_app_dir) / "app.js"
            gen_app.write_text(rewritten_app, encoding="utf-8")
            chk_gen = subprocess.run(["node", "--check", str(gen_app)], capture_output=True, text=True, check=False)
            self.assertEqual(chk_gen.returncode, 0, chk_gen.stderr)

        degraded_start = rewritten_app.index("async function renderDegradedGoalView(outer){")
        degraded_end = rewritten_app.index("async function start(){", degraded_start)
        degraded_src = rewritten_app[degraded_start:degraded_end]
        standalone_start = app_js.index("async function renderDegradedGoalView(outer){")
        standalone_end = app_js.index("async function start(){", standalone_start)
        standalone_src = app_js[standalone_start:standalone_end]
        degraded_probe = r"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

function makeNode(tag, text='') {
  return {
    tagName: tag.toUpperCase(), id: '', href: '', hidden: false, textContent: text, children: [],
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = [...items]; },
    collectText() { return [this.textContent, ...this.children.map(c => c?.collectText ? c.collectText() : (c?.textContent || ''))].join('\n'); },
    findLinks() {
      const out = this.tagName === 'A' ? [this] : [];
      for (const c of this.children) if (c?.findLinks) out.push(...c.findLinks());
      return out;
    },
  };
}
async function runDegraded(src, allowPlain, search, handler, extraNodes = {}) {
  const host = makeNode('div'); host.hidden = true;
  const form = extraNodes.form || makeNode('form'); form.hidden = false;
  let noticeText = '';
  const launch = extraNodes.launch || Object.assign(makeNode('button'), { hidden: true });
  const nodes = { 'goal-team': host, launch, ...extraNodes };
  const ctx = {
    ALLOW_PLAIN_CREATION: allowPlain,
    URLSearchParams,
    location: { search, reload(){} },
    document: { createElement: tag => makeNode(tag), createTextNode: text => ({ textContent: text }) },
    byId: id => nodes[id] || null,
    node: (tag, text) => makeNode(tag, text),
    form,
    notice: t => { noticeText = t; },
    request: handler,
  };
  const fn = vm.runInNewContext(src + '\n;renderDegradedGoalView;', ctx);
  await fn({ enabled: true, drafts: [] });
  return { host, form, launch, noticeText, rendered: host.collectText(), links: host.findLinks() };
}

// 1) ?goal=... 深链走 /api/outer-canary/get，解析真实 artifact_reviews[].files 与 journey.instruction
const rGoal = await runDegraded(process.argv[1], false, '?goal=wb-fallback-42', async (path, body) => {
  assert.equal(path, '/api/outer-canary/get');
  assert.equal(body.ticket_id, 'wb-fallback-42');
  return {
    id: 'wb-fallback-42', title: '降级可读工单标题', status: 'AUTHORIZED',
    summary: '已完成交付汇总',
    journey: { station: 'delivery', instruction: '已完成独立验收，可查看归档交付。' },
    execution: {
      status: 'completed',
      goal_execution: {
        artifact_reviews: [
          { sequence: 2, state: 'accepted', artifact_sha256: 'deadbeef12345678', files: { 'reports/brief.md': 'abcdef0123456789' } },
        ],
      },
    },
  };
});
assert.equal(rGoal.host.hidden, false);
assert.equal(rGoal.form.hidden, true);
assert.equal(rGoal.launch.hidden, true);
assert.match(rGoal.rendered, /团队工单降级视图/);
assert.match(rGoal.rendered, /降级可读工单标题/);
assert.match(rGoal.rendered, /当前进展：已完成独立验收，可查看归档交付。/);
assert.match(rGoal.rendered, /交付 v2 文件：reports\/brief\.md/);
assert.ok(rGoal.links.some(a => a.href === '/?new=plain#tasks'), 'formal canary degraded view must link plain creation back to main workbench');

// 1b) 无需人工签收的自动验收交付（仅 execution.goal_delivery，无 artifact_reviews）也必须在降级视图展示，且与 artifact_reviews 同摘要时去重
const rAuto = await runDegraded(process.argv[1], false, '?goal=wb-auto-7', async () => ({
  id: 'wb-auto-7', title: '自动验收交付工单', status: 'AUTHORIZED',
  journey: { station: 'delivery', instruction: '已完成独立验收，可查看归档交付。' },
  execution: {
    status: 'completed',
    goal_delivery: { assignment: 'assign-auto-1', sequence: 1, artifact_sha256: 'feedface12345678', files: { 'out/summary.md': '1234567890abcdef' } },
  },
}));
assert.match(rAuto.rendered, /交付 v1 文件：out\/summary\.md/);

const rDedup = await runDegraded(process.argv[1], false, '?goal=wb-auto-8', async () => ({
  id: 'wb-auto-8', title: '去重交付工单', status: 'AUTHORIZED',
  execution: {
    status: 'completed',
    // goal_delivery 缺少 sequence，artifact_reviews 带有签收版本号 v2：去重必须保留 v2 版本号
    goal_delivery: { assignment: 'assign-dup-1', artifact_sha256: 'aaaabbbbccccdddd', files: { 'out/report.md': '1111222233334444' } },
    goal_execution: {
      artifact_reviews: [
        { assignment: 'assign-dup-1', sequence: 2, state: 'accepted', artifact_sha256: 'aaaabbbbccccdddd', files: { 'out/report.md': '1111222233334444' } },
      ],
    },
  },
}));
assert.equal((rDedup.rendered.match(/out\/report\.md/g) || []).length, 1, 'duplicate goal_delivery & artifact_reviews must be deduplicated');
assert.match(rDedup.rendered, /交付 v2 文件：out\/report\.md/, 'deduplication must keep signed-off sequence v2 over unsequenced goal_delivery');

// 2) 盲评工单在锁票前不得在降级视图披露原始文件名、归档摘要或历史交付文件；锁票后恢复展示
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
const rBlindPre = await runDegraded(process.argv[1], false, '?goal=wb-blind-1', async () => blindPayload);
assert.doesNotMatch(rBlindPre.rendered, /secret\/team_answer\.md/);
assert.doesNotMatch(rBlindPre.rendered, /9999aaaa8888bbbb/);
assert.doesNotMatch(rBlindPre.rendered, /prior\/secret\.md/);
assert.match(rBlindPre.rendered, /盲评锁票前保护状态/);
assert.match(rBlindPre.rendered, /当前进展：请逐例比较匿名回应/);

const blindLockedPayload = {
  ...blindPayload,
  blind_review: { ...blindPayload.blind_review, status: 'locked' },
};
const rBlindPost = await runDegraded(process.argv[1], false, '?goal=wb-blind-1', async () => blindLockedPayload);
assert.match(rBlindPost.rendered, /交付 v2 文件：secret\/team_answer\.md/);

// 3) ?outer_event=... 深链走 /api/outer-canary/event 并呈现关联工单入口
const rEvt = await runDegraded(process.argv[1], false, '?outer_event=evt-fallback-9', async (path, body) => {
  assert.equal(path, '/api/outer-canary/event');
  assert.equal(body.event_id, 'evt-fallback-9');
  return { event_id: 'evt-fallback-9', state: 'DONE', ticket_id: 'wb-fallback-42' };
});
assert.match(rEvt.rendered, /收件回执 evt-fallback-9/);
assert.match(rEvt.rendered, /打开已关联工单 wb-fallback-42/);

// 4) 正式灰度 /workbench 首页降级（ALLOW_PLAIN_CREATION=false）保持表单与 #launch 隐藏，提供返回主工作台普通建单链接
const rCanaryRoot = await runDegraded(process.argv[1], false, '', async () => ({}));
assert.equal(rCanaryRoot.form.hidden, true);
assert.equal(rCanaryRoot.launch.hidden, true);
assert.ok(rCanaryRoot.links.some(a => a.href === '/?new=plain#tasks'));

// 5) 独立工作台首页降级（ALLOW_PLAIN_CREATION=true）保持 #new 可见、绑定 #launch、禁用团队选项与同意框
{
  let focusedGoal = false;
  const workflowEl = { checked: true, disabled: false };
  const goalInput = { focus() { focusedGoal = true; } };
  const form = Object.assign(makeNode('form'), { hidden: false, elements: { workflow: workflowEl, goal: goalInput } });
  const optIn = makeNode('div'); optIn.hidden = false;
  const consentField = makeNode('div'); consentField.hidden = false;
  const consent = Object.assign(makeNode('input'), { checked: true, disabled: false, required: true });
  const goalMsg = makeNode('p'); goalMsg.hidden = false;
  const submitBtn = makeNode('button', '登记目标');
  const executionBox = Object.assign(makeNode('details'), { hidden: true, open: false });
  const launch = makeNode('button'); launch.hidden = true;
  const rStandalone = await runDegraded(process.argv[2], true, '', async () => ({}), {
    form, 'outer-opt-in': optIn, 'router-consent-field': consentField,
    'router-consent': consent, 'goal-entry-message': goalMsg, 'create-task-submit': submitBtn,
    'execution': executionBox, launch,
  });
  assert.equal(rStandalone.form.hidden, false, 'standalone root degraded view must keep plain ticket form visible');
  assert.equal(workflowEl.checked, false);
  assert.equal(workflowEl.disabled, true);
  assert.equal(optIn.hidden, true);
  assert.equal(consentField.hidden, true);
  assert.equal(consent.disabled, true);
  assert.equal(consent.required, false);
  assert.equal(submitBtn.textContent, '登记任务');
  assert.equal(executionBox.hidden, false);
  assert.equal(executionBox.open, true);
  assert.equal(launch.hidden, false);
  assert.equal(typeof launch.onclick, 'function');
  form.hidden = true;
  launch.onclick();
  assert.equal(form.hidden, false);
  assert.equal(focusedGoal, true);
}

// 6) 独立工作台服务端关闭 workbench_entry=false 时，降级视图不得开放建单表单
{
  const form = makeNode('form'); form.hidden = false;
  const launch = makeNode('button'); launch.hidden = false;
  const ctx = {
    ALLOW_PLAIN_CREATION: true,
    URLSearchParams,
    location: { search: '', reload(){} },
    document: { createElement: tag => makeNode(tag), createTextNode: text => ({ textContent: text }) },
    byId: id => ({ 'goal-team': makeNode('div'), launch })[id] || null,
    node: (tag, text) => makeNode(tag, text),
    form,
    notice(t) { ctx.noticeText = t; },
    noticeText: '',
    request: async () => ({}),
  };
  const fn = vm.runInNewContext(process.argv[2] + '\n;renderDegradedGoalView;', ctx);
  await fn({ enabled: true, workbench_entry: false, drafts: [] });
  assert.equal(form.hidden, true, 'degraded view must hide form when server workbench_entry is false');
  assert.equal(launch.hidden, true);
  assert.match(ctx.noticeText, /未开放建单/);
}

// 7) 降级工单簿 ?station=decision 必须纳入 needs_model_consent=true 的有效草稿，并提供清除筛选链接
{
  const host = makeNode('div'); host.hidden = true;
  const form = makeNode('form');
  const ctx = {
    ALLOW_PLAIN_CREATION: false,
    URLSearchParams,
    location: { pathname: '/workbench', search: '?station=decision', reload(){} },
    document: { createElement: tag => makeNode(tag), createTextNode: text => ({ textContent: text }) },
    byId: id => id === 'goal-team' ? host : null,
    node: (tag, text) => makeNode(tag, text),
    form,
    notice() {},
    request: async () => ({}),
  };
  const fn = vm.runInNewContext(process.argv[1] + '\n;renderDegradedGoalView;', ctx);
  await fn({
    enabled: true,
    drafts: [
      { id: 'wb-consent-1', title: '待授权渠道草稿', status: 'DRAFT', needs_model_consent: true, journey: { station: 'flight' } },
      { id: 'wb-stopped-1', title: '已取消旧草稿', status: 'STOPPED', needs_model_consent: true, journey: { station: 'dock' } },
    ],
  });
  const text = host.collectText();
  assert.match(text, /待授权渠道草稿/, 'needs_model_consent active draft must appear under station=decision');
  assert.doesNotMatch(text, /已取消旧草稿/, 'stopped draft must NOT appear under station=decision');
  assert.ok(host.findLinks().some(a => a.textContent.includes('清除筛选') && a.href === '/workbench'));
}
console.log('DEGRADED_WORKBENCH_OK');
"""
        res_deg = subprocess.run(
            ["node", "--input-type=module", "-e", degraded_probe, degraded_src, standalone_src],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res_deg.returncode, 0, res_deg.stderr)
        self.assertIn("DEGRADED_WORKBENCH_OK", res_deg.stdout)

        # 验证 formal_home_goal_queue.js 语法合法且 lazy callHistory 在 outer.js 首次加载失败后可点击重试恢复，不缓存空模块
        hq_path = Path(__file__).with_name("formal_home_goal_queue.js")
        chk_hq = subprocess.run(["node", "--check", str(hq_path)], capture_output=True, text=True, check=False)
        self.assertEqual(chk_hq.returncode, 0, chk_hq.stderr)
        hq_src = hq_path.read_text(encoding="utf-8")
        self.assertIn("callHistory: createLazyCallHistory,", hq_src)
        self.assertIn("if (navLedger) navLedger.hidden = !(enabled || canaryConfirmedEnabled);", hq_src)
        self.assertIn("if (navTeamCount) navTeamCount.hidden = true;", hq_src)
        self.assertIn("打开独立团队工单簿", hq_src)
        self.assertIn("查看上一张已登记工单", hq_src)
        self.assertIn("const postDialogGen = dialogOpenGen;", script)
        self.assertIn("const postNavToken = homeQueue?.navToken?.() ?? null;", script)
        self.assertIn("const navChanged = postNavToken !== null && homeQueue?.navToken?.() !== postNavToken;", script)
        self.assertIn("const staleModalOrDraft = formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen;", script)
        self.assertIn("if (teamDefaultsState==='ready' && useSystemDefaultFallback)", script)
        self.assertIn("expectedToken: postNavToken,", script)
        self.assertIn("if(!deferExecutionRefresh) await refresh();", app_js)
        self.assertIn("shouldAbort: () => Boolean(node('#task-dialog')?.open || formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen)", script)
        # 实测：openTeamResult 在发出请求后若导航代次已变化（用户已打开另一张工单）或弹窗重新打开，绝不劫持当前视图或跳转独立页，改为留下上单链接
        otr_start = hq_src.index("  function buildResultTarget(result) {")
        otr_end = hq_src.index("  function showList(name) {", otr_start)
        otr_src = hq_src[otr_start:otr_end]
        otr_probe = r"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

let rejectStage;
let assignedUrl = null;
const taskDialog = { open: false };
const statusChildren = [];
const ctx = {
  URL,
  stageNavToken: 0,
  location: { origin: 'http://127.0.0.1:8765', assign(u) { assignedUrl = String(u); } },
  document: {
    getElementById: id => id === 'task-dialog' ? taskDialog : null,
    createTextNode: t => ({ textContent: t }),
  },
  teamReceipt: { replaceChildren(...items) { statusChildren.splice(0, statusChildren.length, ...items); } },
  create: (tag, text, cls) => ({ tagName: tag.toUpperCase(), textContent: text, className: cls, href: '' }),
  ensureStage: () => new Promise((_, rej) => { rejectStage = rej; }),
  enterStage() { throw Error('should not enter stage when aborted'); },
};
const openTeamResult = vm.runInNewContext(process.argv[1] + '\n;openTeamResult;', ctx);
// 1) 提交时导航代次为 0，等待回执期间用户打开工单 B 使 stageNavToken 变为 1 -> 直接取消不进入 ensureStage
ctx.stageNavToken = 1;
const staleNavOutcome = await openTeamResult({ ticket_id: 'wb-prev-A' }, { expectedToken: 0 });
assert.equal(staleNavOutcome, 'cancelled');
assert.equal(assignedUrl, null);
assert.ok(statusChildren.some(n => n.tagName === 'A' && n.href === 'http://127.0.0.1:8765/workbench?goal=wb-prev-A'));

// 2) openTeamResult 等待 ensureStage 期间用户重新打开新建弹窗 -> 模块加载失败时绝不 location.assign
const pending = openTeamResult({ ticket_id: 'wb-prev-1' }, { expectedToken: 1, shouldAbort: () => taskDialog.open });
taskDialog.open = true;
rejectStage(Error('module 503'));
const outcome = await pending;
assert.equal(outcome, 'cancelled');
assert.equal(assignedUrl, null, 'late fallback must NOT navigate away and discard next draft');
const link = statusChildren.find(n => n.tagName === 'A');
assert.ok(link && link.href === 'http://127.0.0.1:8765/workbench?goal=wb-prev-1');
console.log('DEFERRED_RESULT_NAV_OK');
"""
        res_otr = subprocess.run(["node", "--input-type=module", "-e", otr_probe, otr_src], capture_output=True, text=True, check=False)
        self.assertEqual(res_otr.returncode, 0, res_otr.stderr)
        self.assertIn("DEFERRED_RESULT_NAV_OK", res_otr.stdout)
        self.assertIn("await loaded.defaultTeam.reload();", script)
        self.assertIn('<section class="panel full-panel" id="formal-default-team" hidden>', script)
        self.assertIn('</section><div id="live-agents"></div>', script)
        self.assertIn("if (defaultPanel) defaultPanel.hidden = false;", script)
        self.assertIn("if (liveAgents) liveAgents.hidden = true;", script)
        self.assertIn("if (defaultPanel) defaultPanel.hidden = true;", script)
        self.assertIn("if (liveAgents) liveAgents.hidden = false;", script)
        self.assertIn("if (!pendingTeamSubmit) node('#task-dialog').close();", script)
        self.assertIn("for (const id of ['#outer-canary-submit', '#outer-team-canary-submit'])", script)
        lazy_start = hq_src.index("  function createLazyCallHistory(placeholder, call) {")
        lazy_end = hq_src.index("  const clearStageParams =", lazy_start)
        lazy_src = hq_src[lazy_start:lazy_end]
        lazy_probe = r"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

function makeEl(tag) {
  return {
    tagName: tag.toUpperCase(), className: '', type: '', textContent: '', disabled: false,
    isConnected: true, children: [], next: null, removed: false,
    append(...items) { this.children.push(...items); },
    after(node) { this.next = node; },
    remove() { this.removed = true; },
  };
}
let attempts = 0;
let realRefreshes = [];
const ctx = {
  document: { createElement: tag => makeEl(tag) },
  async loadOuterModule() {
    attempts += 1;
    if (attempts === 1) throw Error('temporary 503');
    return {
      callHistory(placeholder, call) {
        return {
          select() {},
          async refresh(id, current) { realRefreshes.push({ id, ok: current(), call }); },
        };
      },
    };
  },
};
const createLazy = vm.runInNewContext(process.argv[1] + '\n;createLazyCallHistory;', ctx);
const placeholder = makeEl('div');
const panel = createLazy(placeholder, () => {});
await panel.refresh('wb-retry-1', () => true);
assert.equal(attempts, 1);
assert.ok(placeholder.next, 'retry fallback box must be inserted on initial load failure');
assert.equal(realRefreshes.length, 0);
const retryBtn = placeholder.next.children.find(c => c.tagName === 'BUTTON');
assert.ok(retryBtn);
const firstBox = placeholder.next;
await retryBtn.onclick();
await new Promise(r => setImmediate(r));
assert.equal(attempts, 2);
assert.equal(firstBox.removed, true, 'retry box must be removed once real callHistory loads');
assert.equal(realRefreshes.length, 1);
assert.equal(realRefreshes[0].id, 'wb-retry-1');
console.log('LAZY_CALL_HISTORY_OK');
"""
        res_lazy = subprocess.run(["node", "--input-type=module", "-e", lazy_probe, lazy_src], capture_output=True, text=True, check=False)
        self.assertEqual(res_lazy.returncode, 0, res_lazy.stderr)
        self.assertIn("LAZY_CALL_HISTORY_OK", res_lazy.stdout)

    def test_calls_endpoint_allows_json_array_while_other_endpoints_reject_arrays(self):
        import subprocess
        board_dir = Path(__file__).resolve().parents[1] / "网页工作台"
        app_js = (board_dir / "app.js").read_text(encoding="utf-8")
        canary_py = (Path(__file__).with_name("prepare_formal_canary.py")).read_text(encoding="utf-8")

        app_start = app_js.index("async function request(path,body){")
        app_end = app_js.index("function button(label,handler){", app_start)
        app_req_src = app_js[app_start:app_end]

        can_start = canary_py.index("  async function canaryRequest(path, body) {")
        can_end = canary_py.index("  const teamUsesGoogle=", can_start)
        can_req_src = canary_py[can_start:can_end]

        probe = r"""
import assert from 'node:assert/strict';
import vm from 'node:vm';

function makeFetch(payload) {
  return async () => ({
    ok: true,
    status: 200,
    async json() { return payload; },
  });
}

async function runSuite(src, fnName, extraCtx) {
  const ctx = { fetch: makeFetch([{ id: 'call-1', role: 'goal_coordinator' }]), ...extraCtx };
  const fn = vm.runInNewContext(src + `\n;${fnName};`, ctx);

  // POST /api/outer/calls 和 /api/outer-canary/calls 返回数组必须放行（外层调用历史真实路径）
  const c1 = await fn('/api/outer/calls', { ticket_id: 'wb-1' });
  assert.equal(Array.isArray(c1), true);
  assert.equal(c1[0].id, 'call-1');
  const c2 = await fn('/api/outer-canary/calls', { ticket_id: 'wb-1' });
  assert.equal(Array.isArray(c2), true);
  const c3 = await fn('/api/outer/calls?ts=1', { ticket_id: 'wb-1' });
  assert.equal(Array.isArray(c3), true);

  // 其他端点（GET/POST）若异常返回数组必须继续拦截为未完整送达
  for (const [p, b] of [
    ['/api/tasks', { name: 'x' }],
    ['/api/outer/team-options', undefined],
    ['/api/outer-canary/team-options', undefined],
    ['/api/outer/get', { ticket_id: 'wb-1' }],
    ['/api/outer/call', { ticket_id: 'wb-1', call_id: 'call-1' }],
  ]) {
    await assert.rejects(() => fn(p, b), /响应未完整送达/);
  }
}

await runSuite(process.argv[1], 'request', { csrf: 'tok-1' });
await runSuite(process.argv[2], 'canaryRequest', { csrf: 'tok-1', session: async () => {} });

// 验证独立工作台 app.js 的 request() 遇到 403 会话失效时先刷新 /api/session 更新 CSRF 再重试一次并保留原请求体
{
  const calls = [];
  let postAttempts = 0;
  const ctx = {
    csrf: 'stale-csrf',
    async fetch(url, opts) {
      calls.push({ url, csrf: opts?.headers?.['X-Odyssey-CSRF'] || null, body: opts?.body || null });
      if (url === '/api/session') return { ok: true, status: 200, async json() { return { csrf: 'fresh-csrf' }; } };
      postAttempts += 1;
      if (postAttempts === 1) return { ok: false, status: 403, async json() { return { error: '会话已过期' }; } };
      return { ok: true, status: 200, async json() { return { ticket_id: 'wb-recovered', ok: true }; } };
    },
  };
  const req = vm.runInNewContext(process.argv[1] + '\n;request;', ctx);
  const frozenBody = { workflow: 'outer', name: '恢复单', goal: '测试续期', request_id: 'req-keep-1' };
  const res = await req('/api/tasks', frozenBody);
  assert.equal(res.ticket_id, 'wb-recovered');
  assert.equal(ctx.csrf, 'fresh-csrf');
  assert.deepEqual(calls.map(c => c.url), ['/api/tasks', '/api/session', '/api/tasks']);
  assert.equal(calls[0].csrf, 'stale-csrf');
  assert.equal(calls[2].csrf, 'fresh-csrf');
  assert.equal(calls[2].body, JSON.stringify(frozenBody));
}
console.log('CALLS_ARRAY_GUARD_OK');
"""
        res = subprocess.run(
            ["node", "--input-type=module", "-e", probe, app_req_src, can_req_src],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("CALLS_ARRAY_GUARD_OK", res.stdout)


class Response:
    def json_response(self, result, status):
        return result, status


if __name__ == "__main__":
    unittest.main()
