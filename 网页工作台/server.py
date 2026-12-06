"""本机工作台。历史项目只读，新任务通过 Autoloop 专用规则执行。"""
import argparse
import hashlib
import json
import os
import sqlite3
import hmac
import re
import secrets
import time
import threading
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from workbench import Workbench, Problem, Store, Hub, is_blind_goal
from outer_decision_http import DecisionBoards, blind_ticket, valid_decision_request

ROOT = Path(__file__).resolve().parent
LEGACY_BOARD = (ROOT/'legacy_snapshot.py').is_file()
if LEGACY_BOARD:
    from legacy_snapshot import snapshot


KINGDOM_KEYS = ('cap','cascade','sand','lake','wooded','metro','snow','seaside','luncheon','bowser')
ART_NAMES = {'world.png','ship.png','mario.png','power-moon.png','red-cappy.png'}
ART_NAMES.update(k+'-person.png' for k in KINGDOM_KEYS)
ART_NAMES.update(k+'-scene.'+('png' if k in ('metro','snow','luncheon') else 'jpg') for k in KINGDOM_KEYS)
LOOPBACK_HOST = '127.0.0.1'
AGY_PILOT_ROUTE = '/api/outer/agy-pilot-run'
OUTER_STREAM_SLOTS = threading.BoundedSemaphore(8)
MAX_OUTER_SNAPSHOT_BYTES = 16 * 1024 * 1024
OUTER_ELAPSED_FIELDS = re.compile(rb'("(?:role|total)_elapsed_seconds":)[0-9]+')


def agy_pilot_directories(runtime, hub_home):
    if runtime is None or hub_home is None:
        raise ValueError('隔离试单需要工作台和中台目录')
    runtime, hub_home = runtime.resolve(), hub_home.resolve()
    temp_root = Path('/private/tmp')
    if (temp_root not in runtime.parents or temp_root not in hub_home.parents
            or runtime == hub_home or runtime in hub_home.parents or hub_home in runtime.parents):
        raise ValueError('隔离试单需要 /private/tmp 下互相独立的工作台和中台目录')
    return runtime, hub_home


def unique_json_object(pairs):
    payload = dict(pairs)
    if len(payload) != len(pairs):
        raise ValueError('JSON 参数重复')
    return payload


def outer_query_value(query, field):
    if not query:
        return None
    if len(query) > 128:
        raise ValueError('查询参数过长')
    params = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=1, errors='strict')
    if set(params) != {field} or not params[field][0]:
        raise ValueError('查询参数无效')
    return params[field][0]


class Handler(BaseHTTPRequestHandler):
    def local(self):
        return self.headers.get('Host') in {
            f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'
        }

    def session(self):
        try:
            cookie = SimpleCookie(self.headers.get('Cookie', ''))
            token = cookie.get('odyssey_session_'+str(self.server.server_port))
            return bool(token and hmac.compare_digest(token.value.encode(), self.server.session_token.encode()))
        except (CookieError, TypeError):
            return False

    def json_response(self, payload, status=200, headers=()):
        self.respond(json.dumps(payload, ensure_ascii=False).encode(), 'application/json; charset=utf-8', status, headers)

    def do_POST(self):
        target = urlsplit(self.path)
        path = target.path
        agy_pilot = path == AGY_PILOT_ROUTE
        dsh = path.startswith('/api/outer-dsh/')
        if dsh:
            token = getattr(self.server, 'dsh_bridge_token', '')
            expected = 'Bearer ' + token
            if (not self.local() or self.client_address[0] != '127.0.0.1' or not token
                    or not hmac.compare_digest(self.headers.get('Authorization', '').encode(), expected.encode())):
                return self.json_response({'error':'DSH 工单通道尚未配对'}, 403)
        elif (not self.local() or not self.session()
              or self.headers.get('Origin') != 'http://' + self.headers['Host']
              or not hmac.compare_digest(self.headers.get('X-Odyssey-CSRF', '').encode(), self.server.csrf.encode())):
            return self.json_response({'error':'请从本机工作台重新打开后操作'}, 403)
        if agy_pilot:
            if self.client_address[0] != LOOPBACK_HOST or self.server.server_address[0] != LOOPBACK_HOST:
                return self.json_response({'error':'Antigravity 隔离试单仅接受本机回环请求'}, 403)
            wb = self.server.workbench
            if (not wb.outer_enabled or not getattr(wb, 'agy_live_pilot', False)
                    or self.server.server_port == 8765):
                return self.json_response({'error':'当前实例未启用 Antigravity 隔离试单'}, 404)
        from superagent.outer_intake import operator_kind
        operator_secret = getattr(self.server,'trial_operator_token','')
        provided = self.headers.get('X-Odyssey-Trial-Operator', '')
        if provided and (not operator_secret or not hmac.compare_digest(provided.encode(), operator_secret.encode())):
            return self.json_response({'error':'试验操作身份无法确认'},403)
        context = operator_kind.set('acceptance_test' if provided else 'owner')
        try:
            if agy_pilot and self.path != AGY_PILOT_ROUTE:
                raise Problem('Antigravity 隔离试单不接受附加路径参数')
            if target.query and path in ('/api/outer/decision_board', '/api/outer/decision_board_submit'):
                raise Problem('确认决策板不接受查询参数')
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 48000 or self.headers.get_content_type() != 'application/json':
                raise Problem('请求格式无效')
            raw_body = self.rfile.read(size)
            body = json.loads(raw_body, object_pairs_hook=unique_json_object if agy_pilot else None)
            if not isinstance(body, dict):
                raise Problem('请求格式无效')
            if dsh:
                return self.dsh_command(path.removeprefix('/api/outer-dsh/'), body)
            if path.startswith('/api/afr/'):
                panel = getattr(self.server,'afr_panel',None)
                if panel is None:
                    raise Problem('当前实例未启用 AFR 本机查询',404)
                return self.json_response(panel.dispatch(path.removeprefix('/api/afr/'),body))
            workbench = self.server.workbench
            if path.startswith('/api/outer/'):
                from outer_channels import dispatch
                cmd = path.removeprefix('/api/outer/')
                if cmd == 'save_team_defaults':
                    if not (getattr(workbench, 'outer_workbench_entry', False) and getattr(workbench, 'outer_goal_team', False)):
                        raise Problem('当前入口未启用小队配置', 404)
                    if set(body) != {'team_roles', 'expected_version'}:
                        raise Problem('请提交带版本号的小队默认配置')
                    expected_version = body['expected_version']
                    if type(expected_version) is not int or not 0 <= expected_version <= 2**53 - 1:
                        raise Problem('小队默认配置版本号无效')
                    from superagent.team_profiles import validate_default_selections
                    try:
                        saved = validate_default_selections(body['team_roles'])
                    except ValueError as error:
                        raise Problem(str(error)) from None
                    with self.server.task_actions:
                        updated, configured, current_saved, current_version = workbench.store.compare_and_set_setting(
                            'team_profile_defaults', saved, expected_version,
                        )
                    if not updated:
                        if current_saved is not None and not isinstance(current_saved, dict):
                            configured, current_saved = False, None
                        return self.json_response({
                            'error': '默认小队已在其他窗口更新，已刷新最新配置并保留您的未保存修改，请核对后再保存。',
                            'conflict': True,
                            'saved_defaults': current_saved,
                            'saved_defaults_configured': configured,
                            'saved_defaults_version': current_version,
                        }, 409)
                    return self.json_response({
                        'ok': True,
                        'saved_defaults': current_saved,
                        'saved_defaults_configured': True,
                        'saved_defaults_version': current_version,
                    })
                if cmd == 'apply_steward_insight':
                    if not (getattr(workbench, 'outer_workbench_entry', False) and getattr(workbench, 'outer_goal_team', False)):
                        raise Problem('当前入口未启用旁路管家操作', 404)
                    if not {'insight_id', 'action'} <= set(body) <= {'insight_id', 'action', 'expected_version', 'preset_id'}:
                        raise Problem('管家建议操作参数无效')
                    insight_id = str(body.get('insight_id') or '').strip()
                    action = str(body.get('action') or '').strip()
                    if not insight_id or len(insight_id) > 64 or action not in ('dismiss', 'restore', 'apply'):
                        raise Problem('管家建议编号或操作类型无效')
                    if action in ('dismiss', 'restore'):
                        with self.server.task_actions:
                            _, raw_dismissed, dismissed_ver = workbench.store.get_setting_state('steward_dismissed_insights')
                            dismissed = [str(x) for x in raw_dismissed] if isinstance(raw_dismissed, list) else []
                            if action == 'dismiss':
                                next_dismissed = sorted(set(dismissed) | {insight_id})[:50]
                                workbench.store.compare_and_set_setting('steward_dismissed_insights', next_dismissed, dismissed_ver)
                                return self.json_response({'ok': True, 'action': 'dismiss', 'insight_id': insight_id, 'dismissed_count': len(next_dismissed)})
                            workbench.store.compare_and_set_setting('steward_dismissed_insights', [], dismissed_ver)
                            return self.json_response({'ok': True, 'action': 'restore', 'dismissed_count': 0})
                    # action == 'apply': 先在全局锁外计算预设目录与校验，再持锁执行 CAS，避免阻塞其他接口
                    expected_version = body.get('expected_version')
                    if type(expected_version) is not int or not 0 <= expected_version <= 2**53 - 1:
                        raise Problem('应用管家路由建议需要默认小队版本号')
                    preset_id = str(body.get('preset_id') or '').strip()
                    if not preset_id:
                        raise Problem('应用管家路由建议需要明确指定推荐预设')
                    from superagent.team_profiles import team_options, validate_default_selections
                    presets = {p['id']: p for p in team_options().get('presets', [])}
                    chosen = presets.get(preset_id)
                    if not chosen or not chosen.get('available') or not chosen.get('selections'):
                        raise Problem('该推荐路由预设当前不可用，请先刷新模型目录', 409)
                    saved = validate_default_selections(chosen['selections'])
                    with self.server.task_actions:
                        updated, configured, current_saved, current_version = workbench.store.compare_and_set_setting(
                            'team_profile_defaults', saved, expected_version,
                        )
                    if not updated:
                        return self.json_response({
                            'error': '默认小队已在其他窗口更新，请刷新核对后再应用管家建议。',
                            'conflict': True,
                            'saved_defaults': current_saved,
                            'saved_defaults_configured': configured,
                            'saved_defaults_version': current_version,
                        }, 409)
                    return self.json_response({
                        'ok': True,
                        'action': 'apply',
                        'insight_id': insight_id,
                        'preset_id': preset_id,
                        'saved_defaults': current_saved,
                        'saved_defaults_configured': True,
                        'saved_defaults_version': current_version,
                    })
                if cmd == 'save_templates':
                    if not workbench.outer_enabled:
                        raise Problem('当前实例未启用智能接单', 404)
                    if set(body) != {'templates', 'expected_version'}:
                        raise Problem('请提交带版本号的工单模板列表')
                    expected_version = body['expected_version']
                    if type(expected_version) is not int or not 0 <= expected_version <= 2**53 - 1:
                        raise Problem('工单模板版本号无效')
                    from superagent.local_references import validate_templates
                    cleaned = validate_templates(body['templates'])
                    with self.server.task_actions:
                        updated, _configured, current_saved, current_version = workbench.store.compare_and_set_setting(
                            'ticket_templates_v1', cleaned, expected_version,
                        )
                    if not updated:
                        return self.json_response({
                            'error': '工单模板已在其他窗口更新，已刷新最新列表，请核对后再保存。',
                            'conflict': True,
                            'templates': current_saved if isinstance(current_saved, list) else [],
                            'version': current_version,
                        }, 409)
                    return self.json_response({'ok': True, 'templates': current_saved, 'version': current_version})
                if cmd == 'inspect_local_refs':
                    if not workbench.outer_enabled:
                        raise Problem('当前实例未启用智能接单', 404)
                    if not {'path'} <= body.keys() <= {'path', 'max_files'}:
                        raise Problem('本机参考路径参数无效')
                    from superagent.local_references import inspect_local_path
                    extra = (ROOT.parent,) if ROOT.parent.is_dir() else ()
                    return self.json_response(inspect_local_path(
                        body.get('path'), max_files=body.get('max_files', 12), extra_roots=extra,
                    ))
                if cmd in ('decision_board', 'decision_board_submit'):
                    if not valid_decision_request(cmd, body):
                        raise Problem('确认决策板参数无效')
                    if not workbench.outer_enabled:
                        raise Problem('当前实例未启用智能接单', 404)
                    # 单实例工作台只有经过 cookie ＋ CSRF 验证的本人会话。
                    with self.server.task_actions:
                        if not hasattr(self.server, '_decision_boards'):
                            self.server._decision_boards = DecisionBoards()
                    scope = (self.server.session_token, operator_kind.get(), body['board_session'])
                    result = self.server._decision_boards.handle(workbench, scope, cmd, body)
                    return self.json_response(result)
                if agy_pilot:
                    from outer_decision_http import run_agy_live_pilot
                    return self.json_response(run_agy_live_pilot(workbench, body, server_port=self.server.server_port))
                if cmd not in ('submit','authorize_model_input','select','get','calls','call','event','approve','pause','resume','stop','accept_artifact','return_artifact','answer_preference','extend_team_budget','lock_blind_ballot'):
                    raise Problem('接口不存在',404)
                if not workbench.outer_enabled:
                    raise Problem('当前实例未启用智能接单',404)
                return self.json_response(dispatch(workbench.outer(),'web',cmd,body))
            if path == '/api/tasks':
                from outer_workbench import create_task
                with self.server.task_actions:
                    legacy_fixture = bool(provided and body.get('allow_model_input') is not True and body.get('allow_antigravity_input') is not True)
                    result = create_task(workbench, body, legacy_fixture=legacy_fixture)
                return self.json_response(result, 201)
            match = re.fullmatch(r'/api/tasks/(wb-[a-f0-9]{32})/(answer|pause|resume|revise|reviewer|handoff|note|move-note)', path)
            if not match:
                raise Problem('接口不存在', 404)
            task_id, action = match.groups()
            if workbench.store.get(task_id).get('goal_execution',{}).get('outer'):
                raise Problem('请使用绑定目标与版本的智能工单入口',409)
            handler = {'note':workbench.store.board_note,'move-note':workbench.store.move_note,'handoff':workbench.store.handoff,'answer':workbench.answer, 'resume':workbench.resume, 'revise':workbench.revise, 'reviewer':workbench.reviewer, 'pause':lambda t, _:workbench.pause(t)}[action]
            with self.server.task_actions:
                result = handler(task_id, body)
            self.json_response(result)
        except Problem as error:
            self.json_response({'error':str(error)}, error.status)
        except (ValueError, TypeError, RecursionError):
            self.json_response({'error':'请求格式无效'}, 400)
        except (OSError, sqlite3.Error, KeyError):
            self.json_response({'error':'任务服务暂不可用，请刷新核对'}, 503)
        finally:
            operator_kind.reset(context)

    def dsh_command(self, command, body):
        from outer_channels import dispatch
        from outer_workbench import create_task

        workbench = self.server.workbench
        service = workbench.outer()
        if command == 'submit' and 'goal' in body:
            return self.json_response(create_task(workbench, {**body, 'workflow':'outer'}, source='dsh'), 201)
        if command == 'download':
            service.get(body['ticket_id'], 'owner')
            relative = body.get('path')
            if not isinstance(relative, str) or not isinstance(body.get('candidate'), str):
                raise Problem('下载须指定原单、作品版本和文件名')
            workbench.require_public_artifact(body['ticket_id'], body['candidate'])
            path, content = workbench.artifact_bytes(body['ticket_id'], relative, candidate=body['candidate'])
            return self.respond(content, 'application/octet-stream', headers=[
                ('Content-Disposition', "attachment; filename*=UTF-8''"+quote(path.name, safe=''))
            ])
        if command not in ('list','get','event','submit','approve','pause','resume','stop','answer_preference',
                           'accept_artifact','return_artifact','extend_team_budget','lock_blind_ballot'):
            raise Problem('接口不存在',404)
        return self.json_response(dispatch(service, 'dsh', command, body))

    def do_GET(self):
        if not self.local():
            self.send_error(403)
            return
        target = urlsplit(self.path)
        route, query = target.path, target.query
        if route == '/api/session':
            return self.json_response({'csrf':self.server.csrf}, headers=[
                ('Set-Cookie', 'odyssey_session_'+str(self.server.server_port)+'='+self.server.session_token+'; HttpOnly; SameSite=Strict; Path=/api/')
            ])
        if route == '/api/outer/team-options':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'}, 403)
            wb = self.server.workbench
            if not (getattr(wb, 'outer_workbench_entry', False) and getattr(wb, 'outer_goal_team', False)):
                return self.json_response({'error':'当前入口未启用小队配置'}, 404)
            from superagent.team_profiles import team_options
            try:
                configured, saved, version = wb.store.get_setting_state('team_profile_defaults')
                if saved is not None and not isinstance(saved, dict):
                    configured, saved = False, None
                return self.json_response({
                    **team_options(),
                    'saved_defaults': saved,
                    'saved_defaults_configured': configured,
                    'saved_defaults_version': version,
                })
            except (Problem, sqlite3.Error, ValueError, OSError):
                return self.json_response({'error':'小队配置暂不可用，请刷新核对'}, 503)
        if route == '/api/outer':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            wb=self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'enabled':False})
            from outer_channels import dispatch
            try:
                return self.json_response({'enabled':True,'workbench_entry':wb.outer_workbench_entry,
                                           'goal_team_enabled':getattr(wb,'outer_goal_team',False),
                                           'drafts':dispatch(wb.outer(),'web','list',{})})
            except (Problem,sqlite3.Error):
                return self.json_response({'error':'暂时无法读取目标草案'},503)
        if route == '/api/outer/team-stats':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            wb = self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'error':'当前实例未启用智能接单'},404)
            try:
                raw_days = outer_query_value(query, 'days') or '30'
                if not re.fullmatch(r'[0-9]{1,3}', raw_days):
                    raise ValueError
                days = int(raw_days)
            except ValueError:
                return self.json_response({'error':'统计天数无效'},400)
            if not 1 <= days <= 365:
                return self.json_response({'error':'统计天数须在 1 至 365 之间'},400)
            from superagent.team_stats import compute_team_stats
            try:
                from outer_channels import OWNER
                return self.json_response(compute_team_stats(wb.store, days=days, actor=OWNER))
            except (Problem, sqlite3.Error, ValueError, OSError):
                return self.json_response({'error':'小队统计暂不可用，请刷新核对'},503)
        if route == '/api/outer/templates':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            wb = self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'error':'当前实例未启用智能接单'},404)
            if query:
                return self.json_response({'error':'工单模板查询不接受额外参数'},400)
            try:
                _configured, saved, version = wb.store.get_setting_state('ticket_templates_v1')
                return self.json_response({
                    'templates': saved if isinstance(saved, list) else [],
                    'version': version,
                })
            except (Problem, sqlite3.Error, ValueError, OSError):
                return self.json_response({'error':'工单模板暂不可用，请刷新核对'},503)
        if route == '/api/outer/runtime-status':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            if query:
                return self.json_response({'error':'双 CLI 状态查询不接受额外参数'},400)
            wb = self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'error':'当前实例未启用智能接单'},404)
            from superagent.agy_sdk import AGENT_CATALOG
            from superagent.drivers.registry import runtime_status_snapshot
            return self.json_response(runtime_status_snapshot(AGENT_CATALOG))
        if route == '/api/outer/agy-status':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            if query:
                return self.json_response({'error':'AGY 状态查询不接受额外参数'},400)
            wb = self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'error':'当前实例未启用智能接单'},404)
            from superagent.agy_sdk import sdk_runtime_status
            return self.json_response(sdk_runtime_status())
        if route == '/api/outer/steward-insights':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            if query:
                return self.json_response({'error':'管家复盘查询不接受额外参数'},400)
            wb = self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'error':'当前实例未启用智能接单'},404)
            try:
                from superagent.agy_sdk.agents import StewardAnalyzer
                from superagent.team_stats import compute_team_stats
                from outer_channels import OWNER
                stats = compute_team_stats(wb.store, days=30, actor=OWNER)
                with wb.store.connect() as db:
                    rows = db.execute(
                        "SELECT t.body, d.body FROM tasks t JOIN outer_tickets d ON t.id=d.id "
                        "WHERE d.actor=? AND d.tenant='default' AND NOT EXISTS "
                        "(SELECT 1 FROM goal_blind_reviews r WHERE r.ticket=t.id) "
                        "ORDER BY t.updated_at DESC LIMIT 100", (OWNER,),
                    ).fetchall()
                notes = []
                for task_json, ticket_json in rows:
                    task, ticket = json.loads(task_json), json.loads(ticket_json)
                    if is_blind_goal(task) or blind_ticket(ticket):
                        continue
                    for review in ((task.get('goal_execution') or {}).get('artifact_reviews') or []):
                        if (isinstance(review, dict) and review.get('state') == 'returned'
                                and isinstance(review.get('reason'), str) and review['reason'].strip()):
                            notes.append(review['reason'])
                _, raw_dismissed, _ = wb.store.get_setting_state('steward_dismissed_insights')
                dismissed_set = {str(x) for x in raw_dismissed} if isinstance(raw_dismissed, list) else set()
                all_insights = [item.to_dict() for item in StewardAnalyzer.distill_insights(
                    return_annotations=notes, team_stats=stats,
                )]
                insights = [item for item in all_insights if item.get('insight_id') not in dismissed_set]
                dismissed_count = len(all_insights) - len(insights)
                payload = {'insights': insights, 'checked_returns': len(notes)}
                if dismissed_count > 0:
                    payload['dismissed_count'] = dismissed_count
                return self.json_response(payload)
            except (Problem, sqlite3.Error, ValueError, OSError):
                return self.json_response({'error':'旁路管家复盘暂不可用，请刷新核对'},503)
        if route == '/api/outer/stream':
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'},403)
            wb = self.server.workbench
            if not getattr(wb,'outer_enabled',False):
                return self.json_response({'error':'当前实例未启用智能接单'},404)
            try:
                ticket_id = outer_query_value(query, 'ticket_id')
            except ValueError:
                return self.json_response({'error':'工单实时进度查询参数无效'},400)
            if ticket_id is not None and not re.fullmatch(r'wb-[0-9a-f]{32}', ticket_id):
                return self.json_response({'error':'工单编号无效'},400)
            return self.stream_outer(ticket_id)
        if route.startswith('/api/tasks'):
            if not self.session():
                return self.json_response({'error':'会话已过期，请刷新'}, 403)
            try:
                if route in ('/api/tasks','/api/tasks/stream'):
                    focus = parse_qs(urlsplit(self.path).query).get('task',[None])[0]
                    if focus:self.server.workbench.store.get(focus)
                    if route.endswith('/stream'):return self.stream_tasks(focus)
                    return self.json_response(self.server.workbench.snapshot(focus))
                draft = re.fullmatch(r'/api/tasks/(wb-[a-f0-9]{32})/draft-preview', route)
                if draft:
                    from outer_channels import OWNER

                    if not self.server.workbench.outer_enabled:
                        raise Problem('当前实例未启用智能接单', 404)
                    try:
                        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=5)
                    except ValueError:
                        raise Problem('初稿预览参数无效') from None
                    required = {'question_id', 'question_revision', 'candidate_digest', 'draft_sha256'}
                    if (not required <= params.keys() or params.keys() - required - {'path'}
                            or any(len(values) != 1 for values in params.values())
                            or not re.fullmatch(r'[1-9][0-9]{0,9}', params['question_revision'][0])):
                        raise Problem('初稿预览参数无效')
                    return self.json_response(self.server.workbench.outer().draft_preview(
                        draft[1], params['question_id'][0], int(params['question_revision'][0]),
                        params['candidate_digest'][0], params['draft_sha256'][0],
                        relative=params.get('path', [None])[0], actor_id=OWNER,
                    ))
                match = re.fullmatch(r'/api/tasks/(wb-[a-f0-9]{32})/(artifact|preview)', route)
                if match:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    relative = params.get('path', [''])[0]
                    version = int(params['version'][0]) if 'version' in params else None
                    candidate = params.get('candidate', [None])[0]
                    if candidate is not None and (not candidate or 'version' in params or match[2] != 'artifact'):
                        raise Problem('候选归档只支持按交付编号下载')
                    self.server.workbench.require_public_artifact(match[1],candidate)
                    if match[2]=='preview':
                        return self.json_response(self.server.workbench.preview(match[1],relative,version))
                    options = {'candidate': candidate} if candidate is not None else {}
                    path,content = self.server.workbench.artifact_bytes(match[1], relative, version, **options)
                    return self.respond(content, 'application/octet-stream', headers=[
                        ('Content-Disposition', "attachment; filename*=UTF-8''"+quote(path.name, safe=''))
                    ])
            except Problem as error:
                return self.json_response({'error':str(error)}, error.status)
            except (OSError, sqlite3.Error, ValueError, KeyError):
                return self.json_response({'error':'任务服务暂不可用'}, 503)
        if route == '/api/state':
            if not LEGACY_BOARD:
                return self.json_response({'error':'发行版不提供历史项目快照'},404)
            try:
                body = json.dumps(snapshot(), ensure_ascii=False).encode()
                self.respond(body, 'application/json; charset=utf-8')
            except (OSError, ValueError, sqlite3.Error, KeyError):
                self.respond(b'{"error":"Local records unavailable"}', 'application/json', 503)
            return
        params = parse_qs(urlsplit(self.path).query)
        cover = route in ('/', '/index.html') and not ('goal' in params or 'task' in params)
        pack = getattr(self.server, 'odyssey_assets', None)
        if cover:
            body = (ROOT / 'cover.html').read_bytes()
            if pack:
                body = body.replace(b'<html lang="zh-CN">', b'<html lang="zh-CN" data-local-art="on">', 1)
            return self.respond(body, 'text/html; charset=utf-8')
        files = {path: 'index.html' for path in ('/', '/index.html', '/workbench')}
        for name in ('style.css','app.js','outer.js','goal_team.js','goal_team.css','intake_dialog.js','cover.css','cover.js',
                     'world.css','odyssey.css','kingdoms.js','globe.js','kingdom_relief.js','travel_art.js',
                     'vendor/three.module.js','vendor/three.core.js','task_presentation.js','journey.js',
                     'frontend/config.js','frontend/entry_config.js','frontend/api.js','frontend/dom_helpers.js',
                     'frontend/blind_review.js','frontend/blind_visibility.js','frontend/degraded_view.js','frontend/ticket_projection.js',
                     'frontend/team_defaults.js','frontend/draft_preview.js','frontend/ticket_sections.js',
                     'frontend/ticket_detail.js','frontend/home_queue.js','frontend/formal_dom.js',
                     'frontend/formal_intake.js','frontend/formal_bridge.js',
                     'frontend/sse_client.js','frontend/artifact_diff.js','frontend/ticket_templates.js',
                     'frontend/local_refs.js','frontend/team_stats_panel.js','frontend/decision_board.js'):
            files['/'+name] = name
        if getattr(self.server,'afr_panel',None):
            files.update({'/afr':'afr.html','/afr.js':'afr.js'})
        if route in files:
            file = ROOT / files[route]
        elif pack and route.startswith('/assets/odyssey/') and route[16:] in ART_NAMES:
            file = pack / route[16:]
            if file.is_symlink():
                self.send_error(404)
                return
        else:
            self.send_error(404)
            return
        if not file.is_file():
            self.send_error(404)
            return
        types = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg'}
        body = file.read_bytes()
        if file.name=='afr.html' and isinstance(self, AfrQueryHandler):
            body = body.replace(b'<header class="mast">', b'<header hidden>', 1)
        if file.name=='index.html' and getattr(self.server,'afr_panel',None):
            body = body.replace(b'</nav>', '<a href="/afr">AFR 本机查询</a></nav>'.encode(),1)
        self.respond(body, types[file.suffix])

    def stream_outer(self, ticket_id=None):
        from outer_channels import dispatch

        if not OUTER_STREAM_SLOTS.acquire(blocking=False):
            return self.json_response({'error':'实时工单连接已满，请稍后重试'}, 503)
        try:
            wb = self.server.workbench
            self.close_connection = True
            self.connection.settimeout(10)
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('Connection', 'close')
            self.end_headers()
            last_digest = None
            idle_ticks = 0
            sequence = 0
            # 总时限含读取和发送，不让慢连接长期独占名额。
            expires = time.monotonic() + 180
            while time.monotonic() < expires:
                payload = {
                    'enabled': True,
                    'workbench_entry': wb.outer_workbench_entry,
                    'goal_team_enabled': getattr(wb, 'outer_goal_team', False),
                    'drafts': dispatch(wb.outer(), 'web', 'list', {}),
                }
                if ticket_id:
                    try:
                        payload['ticket'] = dispatch(wb.outer(), 'web', 'get', {'ticket_id': ticket_id})
                    except Problem as err:
                        payload['ticket_error'] = str(err)
                encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
                if len(encoded) > MAX_OUTER_SNAPSHOT_BYTES:
                    break
                digest = hashlib.sha256(OUTER_ELAPSED_FIELDS.sub(rb'\g<1>0', encoded)).digest()
                if digest != last_digest:
                    # 推送只通知客户端重读，工单内容仍由各自的读接口返回。
                    sequence += 1
                    hint = {'enabled': True, 'drafts': [], 'change': sequence}
                    if ticket_id and payload.get('ticket', {}).get('id') == ticket_id:
                        hint['ticket'] = {'id': ticket_id}
                    self.wfile.write(b'event: snapshot\ndata: ' + json.dumps(hint).encode() + b'\n\n')
                    self.wfile.flush()
                    last_digest = digest
                    idle_ticks = 0
                else:
                    idle_ticks += 1
                    if idle_ticks >= 15:
                        self.wfile.write(b': keepalive\n\n')
                        self.wfile.flush()
                        idle_ticks = 0
                time.sleep(1)
        except (OSError, sqlite3.Error, Problem, ValueError):
            pass
        finally:
            OUTER_STREAM_SLOTS.release()

    def stream_tasks(self,focus=None):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.connection.settimeout(10)
        try:
            for _ in range(150):
                snapshot = self.server.workbench.snapshot(focus)
                self.wfile.write(('data: '+json.dumps(snapshot, ensure_ascii=False)+'\n\n').encode())
                self.wfile.flush()
                time.sleep(2)
        except (OSError, sqlite3.Error):
            pass

    def respond(self, body, content_type, status=200, headers=()):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)


class AfrQueryHandler(Handler):
    """独立本机读端只复用查询协议，不创建工单执行器。"""

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/':
            self.path = '/afr'
        elif path not in ('/afr', '/afr.js', '/style.css', '/api/session'):
            return self.send_error(404)
        super().do_GET()

    def do_POST(self):
        if self.path not in ('/api/afr/search', '/api/afr/read'):
            return self.send_error(404)
        super().do_POST()

    def log_request(self, code='-', size='-'):
        # 查询诊断只需状态码，忽略可能含私人检索词的 URL。
        self.log_message("HTTP %s", code)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--snapshot', action='store_true')
    parser.add_argument('--feishu-socket')
    parser.add_argument('--feishu-decision-key',type=Path)
    parser.add_argument('--runtime',type=Path)
    parser.add_argument('--hub-home',type=Path)
    parser.add_argument('--goal-pilot',action='store_true')
    parser.add_argument('--goal-contract',type=Path, help='目标试点默认验收契约 JSON')
    parser.add_argument('--goal-team',action='store_true', help='启用隔离多工作包路线')
    parser.add_argument('--outer-intelligence',action='store_true',help='在隔离目标试点启用版本化智能接单')
    parser.add_argument('--outer-goal-team',action='store_true',help='只在合成隔离目录启用全 GPT 工单')
    parser.add_argument('--outer-workbench-entry',action='store_true',help='允许从普通建单表单选择目标试点')
    parser.add_argument('--agy-live-pilot',action='store_true',help='在非 8765 隔离实例启用 Antigravity 试单接口校验，真实 CLI 仍关闭')
    parser.add_argument('--odyssey-assets',type=Path,default=(ROOT/'assets/odyssey' if (ROOT/'assets/odyssey').is_dir() else None),help='本机原版画册目录，仅开放已知地图素材')
    parser.add_argument('--afr-root',type=Path,help='AFR v1 CLI 所在仓库绝对路径')
    parser.add_argument('--afr-python',type=Path,help='本机运行 AFR CLI 的 Python 3.11+')
    parser.add_argument('--afr-vault',type=Path,help='本机 AFR 查询固定知识库绝对路径')
    parser.add_argument('--afr-query-only',action='store_true',help='仅运行本机知识库查询服务')
    parser.add_argument('--outer-model-timeout', type=int, metavar='SECONDS',
                        help='试点接单和验收设计单次模型时限，1 至 120 秒')
    args = parser.parse_args()
    if args.agy_live_pilot:
        if not args.outer_intelligence or not args.goal_pilot or args.port == 8765 or args.snapshot or args.afr_query_only:
            parser.error('Antigravity 隔离试单需要启用非 8765 的独立智能接单目标试点')
        try:
            args.runtime, args.hub_home = agy_pilot_directories(args.runtime, args.hub_home)
        except (OSError, RuntimeError, ValueError):
            parser.error('Antigravity 隔离试单需要 /private/tmp 下互相独立的工作台和中台目录')
    afr_settings = (args.afr_root,args.afr_python,args.afr_vault)
    afr_panel = None
    if any(afr_settings):
        if not all(afr_settings):
            parser.error('AFR 查询需要同时指定程序、解释器和知识库')
        from afr_panel import AfrPanel
        try:
            afr_panel = AfrPanel(*afr_settings)
        except (OSError, ValueError):
            parser.error('AFR 程序、解释器、知识库配置无效')
    if args.afr_query_only:
        if not afr_panel or args.snapshot or args.feishu_socket or args.outer_intelligence or args.goal_pilot:
            parser.error('独立查询仅支持配置 AFR 知识库')
        with ThreadingHTTPServer(('127.0.0.1', args.port), AfrQueryHandler) as server:
            server.afr_panel = afr_panel
            server.session_token = secrets.token_urlsafe(32)
            server.csrf = secrets.token_urlsafe(32)
            server.serve_forever()
        raise SystemExit(0)
    dsh_token = os.environ.pop('AUTOLOOP_DSH_BRIDGE_TOKEN', '') if args.outer_goal_team else ''
    trial_token = os.environ.pop('AUTOLOOP_TRIAL_OPERATOR_TOKEN', '') if args.outer_goal_team else ''
    if args.outer_goal_team and (
            not args.outer_intelligence or not args.goal_pilot or args.port == 8765 or not args.runtime
            or Path('/private/tmp') not in args.runtime.resolve().parents
            or not (args.runtime.resolve().parent/'.goal-team-pilot').is_file()
            or any(token and not re.fullmatch(r'[0-9a-f]{64}', token) for token in (dsh_token, trial_token))):
        parser.error('目标模式须使用独立合成试点目录和有效的 DSH 配对设置')
    outer_model = None
    if args.outer_model_timeout is not None:
        if not args.outer_intelligence or not 1 <= args.outer_model_timeout <= 120:
            parser.error('模型时限仅用于智能接单试点，范围为 1 至 120 秒')
        from superagent.outer_model import CodexOuterModel
        outer_model = CodexOuterModel(timeout=args.outer_model_timeout)
    if args.odyssey_assets and not all((args.odyssey_assets/name).is_file() and not (args.odyssey_assets/name).is_symlink() for name in ART_NAMES):
        parser.error('画册不完整或包含链接，请指定原版素材目录')
    if args.outer_intelligence and not (args.goal_pilot and args.runtime and args.hub_home):
        parser.error('智能接单需要显式指定目标试点、runtime 和 hub-home')
    if args.outer_workbench_entry and not args.outer_intelligence:
        parser.error('普通入口试点须同时启用智能接单')
    if args.outer_intelligence and (args.goal_contract or args.goal_team):
        parser.error('智能接单采用每张工单已批准的验收契约')
    if args.outer_intelligence and (args.runtime.resolve()==(ROOT/'.runtime').resolve() or
                                    args.hub_home.resolve()==(Path.home()/'.agent-autoloop').resolve()):
        parser.error('智能接单试点需要独立工作台和中台目录')
    if args.snapshot:
        if not LEGACY_BOARD:parser.error('发行版不支持生成历史项目快照')
        (ROOT / 'snapshot.json').write_text(json.dumps(snapshot(), ensure_ascii=False, indent=2))
        print('已生成脱敏展示快照')
    else:
        server = ThreadingHTTPServer((LOOPBACK_HOST, args.port), Handler)
        if args.goal_pilot and (not args.runtime or not args.hub_home):
            parser.error('目标试点须显式指定工作台目录和中台目录')
        goal_contract = None
        if args.goal_team and not (args.goal_pilot and args.goal_contract):
            parser.error('多工作包试点需要目标验收契约')
        if args.goal_contract:
            if not args.goal_pilot:
                parser.error('验收契约须用于目标试点')
            from superagent.goal_checks import normalize
            try:
                goal_contract = normalize(json.loads(args.goal_contract.read_text()))
            except (OSError, ValueError) as error:
                parser.error(f'验收契约无效：{error}')
        server.workbench = Workbench(Store(args.runtime) if args.runtime else None,
                                    Hub(args.hub_home) if args.hub_home else None,
                                    goal_enabled=args.goal_pilot, goal_contract=goal_contract,goal_team=args.goal_team,
                                    outer_enabled=args.outer_intelligence, outer_model=outer_model,
                                    outer_workbench_entry=args.outer_workbench_entry)
        server.workbench.outer_goal_team = args.outer_goal_team
        server.workbench.agy_live_pilot = args.agy_live_pilot
        server.dsh_bridge_token = dsh_token
        server.trial_operator_token = trial_token
        server.odyssey_assets = args.odyssey_assets.resolve() if args.odyssey_assets else None
        server.task_actions = threading.Lock()
        server.afr_panel = afr_panel
        if args.feishu_socket:
            from private_intake import serve_private
            decision_key=None
            if args.feishu_decision_key:
                keypath=args.feishu_decision_key
                if keypath.is_symlink() or keypath.stat().st_mode & 0o077 or keypath.stat().st_uid!=os.getuid():
                    parser.error('手机决定密钥文件必须为本人私有')
                decision_key=keypath.read_bytes()
                if len(decision_key)!=32:parser.error('手机决定密钥应为 32 字节')
            server.feishu_intake=serve_private(args.feishu_socket,server.workbench.store,server.workbench,server.task_actions,decision_key)
        server.session_token = secrets.token_urlsafe(32)
        server.csrf = secrets.token_urlsafe(32)
        if args.outer_intelligence:
            from superagent.outer_intake import OUTER_WORKERS

            outer = server.workbench.outer()
            from superagent.ticket_dispatcher import TeamDispatcher

            def legacy_intake_loop():
                while True:
                    try:
                        outer.drain(limit=1)
                    except Exception as error:
                        print('历史接单事件待核对', type(error).__name__, flush=True)
                    time.sleep(1)

            for _ in range(OUTER_WORKERS):
                threading.Thread(target=legacy_intake_loop, daemon=True).start()
            if args.outer_goal_team:
                if args.outer_model_timeout is not None:
                    from superagent.outer_model import CodexTicketTeamModel
                    outer.team_model = CodexTicketTeamModel(timeout=args.outer_model_timeout)
                dispatcher = TeamDispatcher(outer)
                threading.Thread(target=dispatcher.serve, daemon=True, name='ticket-router').start()
        def reconcile_loop():
            while True:
                try:
                    with server.task_actions:server.workbench.reconcile()
                except Exception:
                    print('修改请求协调暂不可用；持久请求保留',flush=True)
                time.sleep(2)
        threading.Thread(target=reconcile_loop,daemon=True).start()
        print(f'Local: http://127.0.0.1:{args.port}', flush=True)
        server.serve_forever()
