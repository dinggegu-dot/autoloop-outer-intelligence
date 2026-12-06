"""8765 工作台的回环网关，校验工单版本与自由文字的发送授权。"""
import hashlib
import hmac
from http.client import HTTPConnection, HTTPException
from http.cookies import SimpleCookie
import json
import os
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from formal_outer_canary_wire import client_ticket, response_proof


SYNTHETIC_ORDER = {
    "workflow": "outer",
    "name": "合成文件名查询与增量索引",
    "goal": (
        "交付 search.py 和 update.py 两个命令行工具。search.py 的第一个参数是文件名前缀，"
        "其余参数是文件名，按文件名升序输出包含命中数组的 JSON。"
        "update.py 的三个参数分别是已有文件名、新增文件名、删除文件名，均用逗号分隔。"
        "返回包含更新后文件名数组的 JSON，并按文件名升序输出。"
    ),
    "acceptance": (
        'search.py alpha alphabet.md beta.txt alpha.txt 输出 {"matches":["alpha.txt","alphabet.md"]}。'
        'search.py z beta.txt alpha.txt 输出 {"matches":[]}。'
        'update.py beta.txt,alpha.txt alpine.md beta.txt 输出 {"filenames":["alpha.txt","alpine.md"]}。'
        'update.py zebra.md,old.md apple.md,zebra.md old.md 输出 {"filenames":["apple.md","zebra.md"]}。'
    ),
    "request_id": "11111111-2222-4333-8444-101010101021",
}
FIXTURE = {"workflow": "outer", "fixture": "filename-index-v2"}
TEAM_FIXTURE = {"workflow": "outer", "fixture": "goal-team-brief-v1"}
TEAM_ORDER = {
    "workflow": "outer",
    "name": "合成活动简报 · 团队审稿",
    "goal": (
        "制作 stable-outline.html，网页标题为 Plan Sheet，含一级标题 Source Outline 和元素 brief-outline。"
        "制作 stable-brief.html，网页标题为 Event Brief，含一级标题 Launch Brief 和元素 release-notice。"
        "所有活动和材料均为合成示例。"
    ),
    "acceptance": (
        "验收一：stable-outline.html 的网页标题是 Plan Sheet，一级标题 Source Outline 出现一次，ID 为 brief-outline 的元素出现一次。"
        "验收二：stable-brief.html 的网页标题是 Event Brief，一级标题 Launch Brief 出现一次，ID 为 release-notice 的元素出现一次。"
    ),
    "request_id": "11111111-2222-4333-8444-101010101023",
    "team_review_mode": "review_and_decide",
}
PREFIX = "/api/outer-canary/"
TICKET = r"wb-[a-f0-9]{32}"
FRONTEND_MODULES = (
    "config.js",
    "entry_config.js",
    "api.js",
    "dom_helpers.js",
    "blind_review.js",
    "blind_visibility.js",
    "degraded_view.js",
    "ticket_projection.js",
    "team_defaults.js",
    "draft_preview.js",
    "ticket_sections.js",
    "ticket_detail.js",
    "home_queue.js",
    "formal_dom.js",
    "formal_intake.js",
    "formal_bridge.js",
    "sse_client.js",
    "artifact_diff.js",
    "ticket_templates.js",
    "local_refs.js",
    "team_stats_panel.js",
    "decision_board.js",
)
ASSETS = {
    "/workbench": "index.html",
    "/outer-canary/app.js": "app.js",
    "/outer-canary/ticket_route.js": "ticket_route.js",
    "/outer-canary/outer.js": "outer.js",
    "/outer-canary/style.css": "style.css",
    "/outer-canary/goal_team.js": "goal_team.js",
    "/outer-canary/goal_team.css": "goal_team.css",
    "/outer-canary/bowser.png": "bowser.png",
    "/outer-canary/peach.png": "peach.png",
    "/outer-canary/task_presentation.js": "task_presentation.js",
    **{f"/outer-canary/frontend/{name}": f"frontend/{name}" for name in FRONTEND_MODULES},
}
MIMES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png"}
VERSION_FIELDS = {"ticket_id", "revision", "request_id"}
CONTRACT_FIELDS = VERSION_FIELDS | {"goal_revision", "acceptance_revision"}
CONSENT = "allow_model_input"
GOOGLE_CONSENT = "allow_antigravity_input"
CONTROL_FIELDS = {
    "get": {"ticket_id"}, "calls": {"ticket_id"}, "call": {"ticket_id", "call_id"}, "event": {"event_id"},
    "approve": CONTRACT_FIELDS,
    "pause": VERSION_FIELDS, "resume": VERSION_FIELDS, "stop": VERSION_FIELDS,
    "accept_artifact": CONTRACT_FIELDS | {"candidate", "artifact_sha256"},
    "return_artifact": CONTRACT_FIELDS | {"candidate", "artifact_sha256", "reason", CONSENT},
    "answer_preference": CONTRACT_FIELDS | {"question_id", "question_revision", "candidate_digest", "answer"},
    "submit": VERSION_FIELDS | {"text", CONSENT},
    "authorize_model_input": VERSION_FIELDS | {CONSENT},
    "select": {"event_id", "ticket_id", "request_id"},
    "extend_team_budget": VERSION_FIELDS | {"mandate_revision", "additional_minutes", "additional_roles"},
}
MAX_REQUEST = 48000
MAX_RESPONSE = 16 * 1024 * 1024
OUTER_STREAM_SLOTS = threading.BoundedSemaphore(8)
OUTER_ELAPSED_FIELDS = re.compile(rb'("(?:role|total)_elapsed_seconds":)[0-9]+')
ORDER_TEXT_LIMITS = {"name": 80, "goal": 6000, "acceptance": 4000}


def canonical_uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def valid_text(value, limit, *, blank=False):
    if not isinstance(value, str) or len(value) > limit or "\0" in value or (not blank and not value.strip()):
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def request_bytes(body):
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def bounded_body(body):
    try:
        return len(request_bytes(body)) <= MAX_REQUEST
    except (ValueError, TypeError, RecursionError):
        return False


def query_value(query, field):
    if not query:
        return None
    if len(query) > 128:
        raise ValueError("查询参数过长")
    params = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=1, errors="strict")
    if set(params) != {field} or not params[field][0]:
        raise ValueError("查询参数无效")
    return params[field][0]


def valid_team_roles(value):
    return (isinstance(value, dict) and 1 <= len(value) <= 12
            and all(isinstance(role, str) and re.fullmatch(r'[a-z_]{1,24}', role)
                    and isinstance(choice, dict) and set(choice) == {'runtime', 'model', 'effort'}
                    and all(isinstance(item, str) and re.fullmatch(r'[a-z0-9._-]{0,64}', item)
                            for item in choice.values())
                    for role, choice in value.items()))


def valid_custom_order(body):
    base_required = ORDER_TEXT_LIMITS.keys() | {"workflow", "request_id"}
    allowed_keys = base_required | {CONSENT, GOOGLE_CONSENT, "team_review_mode", "team_roles"}
    has_consent = (
        (CONSENT in body and body[CONSENT] is True)
        or (GOOGLE_CONSENT in body and body[GOOGLE_CONSENT] is True and "team_roles" in body)
    )
    return (isinstance(body, dict) and base_required <= body.keys() <= allowed_keys
            and body["workflow"] == "outer" and has_consent
            and (CONSENT not in body or body[CONSENT] is True)
            and (GOOGLE_CONSENT not in body or body[GOOGLE_CONSENT] is True)
            and canonical_uuid(body["request_id"])
            and body["request_id"] not in (SYNTHETIC_ORDER["request_id"], TEAM_ORDER["request_id"])
            and body.get("team_review_mode", "review") in ("adaptive_review", "review", "review_and_decide")
            and ("team_roles" not in body or valid_team_roles(body["team_roles"]))
            and all(valid_text(body[key], limit, blank=key != "goal") for key, limit in ORDER_TEXT_LIMITS.items())
            and len(request_bytes(body)) <= MAX_REQUEST)


def valid_answer(answer):
    return (isinstance(answer, dict) and answer.keys() <= {"option_id", "text"}
            and ("option_id" not in answer or matches(r"[a-z0-9_-]{1,40}", answer["option_id"]))
            and valid_text(answer.get("text", ""), 2000, blank=True)
            and bool(answer.get("option_id") or answer.get("text", "").strip()))


def valid_requirements(value):
    return (isinstance(value, list) and 1 <= len(value) <= 12
            and all(matches(r"req-[a-f0-9]{32}", item) for item in value) and len(set(value)) == len(value))


def valid_revision(value):
    return type(value) is int and 0 < value <= 2**53 - 1


FIELD_CHECKS = {
    "ticket_id": lambda v: matches(TICKET, v),
    "event_id": lambda v: matches(r"evt-[a-f0-9]{32}", v),
    "call_id": lambda v: matches(r"(?:call-)?[a-f0-9]{12,64}", v),
    "request_id": canonical_uuid,
    "revision": valid_revision,
    "goal_revision": valid_revision,
    "acceptance_revision": valid_revision,
    "question_revision": valid_revision,
    "mandate_revision": valid_revision,
    "question_id": lambda v: matches(r"(?:q-)?[a-f0-9]{32}", v),
    "candidate": lambda v: matches(r"[a-f0-9]{32}", v),
    "candidate_digest": lambda v: matches(r"[a-f0-9]{64}", v),
    "artifact_sha256": lambda v: matches(r"[a-f0-9]{64}", v),
    "require_signoff": lambda v: type(v) is bool,
    "answer": valid_answer,
    "reason": lambda v: valid_text(v, 2000),
    "text": lambda v: valid_text(v, 6000),
    CONSENT: lambda v: v is True,
    GOOGLE_CONSENT: lambda v: v is True,
    "replace_requirement_ids": valid_requirements,
    "withdraw_requirement_ids": valid_requirements,
    "intent": lambda v: v in ("supplement", "change", "continue", "proposal"),
    "direction_owner": lambda v: v in ("owner", "team"),
    "additional_minutes": lambda v: type(v) is int and v in (0, 15, 30, 60),
    "additional_roles": lambda v: type(v) is int and v in (0, 5, 10),
}


def command_uses_model_input(command, body):
    """判断已通过格式校验的操作是否提交新的自由文字。"""
    return command in {"submit", "return_artifact"} or (
        command == "answer_preference" and bool(body["answer"].get("text", "").strip()))


def valid_decision_request(command, body):
    if not isinstance(body, dict):
        return False
    session = body.get('board_session')
    if not isinstance(session, str) or re.fullmatch(r'[a-f0-9]{32}', session) is None:
        return False
    if command == 'decision_board':
        return (
            {'ticket_id', 'revision', 'board_session'} <= body.keys()
            <= {'ticket_id', 'revision', 'board_session', 'round_index'}
            and isinstance(body['ticket_id'], str)
            and re.fullmatch(r'wb-[a-f0-9]{32}', body['ticket_id']) is not None
            and type(body['revision']) is int and 0 <= body['revision'] <= 2**53 - 1
            and type(body.get('round_index', 1)) is int and 1 <= body.get('round_index', 1) <= 2
        )
    if command != 'decision_board_submit':
        return False
    if not {'board_id', 'use_all_recommended', 'board_session'} <= body.keys() <= {
        'board_id', 'use_all_recommended', 'board_session', 'selections', 'custom_notes',
    }:
        return False
    board_id = body['board_id']
    recommended = body['use_all_recommended']
    selections = body.get('selections', {})
    notes = body.get('custom_notes', {})
    return (
        isinstance(board_id, str) and re.fullmatch(r'board-[a-f0-9]{32}', board_id) is not None
        and type(recommended) is bool
        and decision_fields(selections, 64, blank=False)
        and decision_fields(notes, 300, blank=True)
        and (not recommended or not selections)
    )


def decision_fields(fields, limit, *, blank):
    if not isinstance(fields, dict) or len(fields) > 4:
        return False
    for key, value in fields.items():
        if (not isinstance(key, str) or re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', key) is None
                or not isinstance(value, str) or len(value) > limit or '\0' in value
                or (not blank and not value.strip())):
            return False
        try:
            value.encode('utf-8')
        except UnicodeError:
            return False
    return True


def valid_command(command, body):
    if command == "save_team_defaults":
        return (isinstance(body, dict) and set(body) == {"team_roles", "expected_version"}
                and (body["team_roles"] is None or valid_team_roles(body["team_roles"]))
                and type(body["expected_version"]) is int and 0 <= body["expected_version"] <= 2**53 - 1
                and len(request_bytes(body)) <= MAX_REQUEST)
    if command == "save_templates":
        return (isinstance(body, dict) and set(body) == {"templates", "expected_version"}
                and isinstance(body["templates"], list) and len(body["templates"]) <= 24
                and type(body["expected_version"]) is int and 0 <= body["expected_version"] <= 2**53 - 1
                and bounded_body(body))
    if command == "inspect_local_refs":
        return (isinstance(body, dict) and {"path"} <= body.keys() <= {"path", "max_files"}
                and valid_text(body.get("path"), 1000)
                and ("max_files" not in body or (type(body["max_files"]) is int and 1 <= body["max_files"] <= 12))
                and bounded_body(body))
    if command == "apply_steward_insight":
        return (isinstance(body, dict)
                and {"insight_id", "action"} <= set(body) <= {"insight_id", "action", "expected_version", "preset_id"}
                and matches(r"[a-zA-Z0-9_-]{1,64}", body.get("insight_id"))
                and body.get("action") in ("dismiss", "restore", "apply")
                and ("expected_version" not in body or (type(body["expected_version"]) is int and 0 <= body["expected_version"] <= 2**53 - 1))
                and ("preset_id" not in body or matches(r"[a-z0-9_-]{1,40}", body.get("preset_id")))
                and bounded_body(body))
    if command in {"decision_board", "decision_board_submit"}:
        return bounded_body(body) and valid_decision_request(command, body)
    fields = CONTROL_FIELDS.get(command)
    if fields is None or not isinstance(body, dict):
        return False
    if GOOGLE_CONSENT in body:
        if (command not in {"submit", "answer_preference", "return_artifact"}
                or body[GOOGLE_CONSENT] is not True
                or len(request_bytes(body)) > MAX_REQUEST):
            return False
        # 支持混合单（双同意）和纯 Antigravity 工单（仅 GOOGLE_CONSENT）；原样转发原始请求体。
        normalized = {key: value for key, value in body.items() if key != GOOGLE_CONSENT}
        if CONSENT not in normalized:
            normalized[CONSENT] = True
        body = normalized
    if command in {"pause", "resume", "stop"} and body.keys() == CONTRACT_FIELDS:
        # 已打开的旧版网页会发契约版本，尚未形成契约时其版本为零。
        return (all(FIELD_CHECKS[key](body[key]) for key in VERSION_FIELDS)
                and all(type(body[key]) is int and 0 <= body[key] <= 2**53 - 1
                        for key in CONTRACT_FIELDS - VERSION_FIELDS))
    if command == "submit" and body.get("intent") == "proposal":
        return (VERSION_FIELDS | {CONSENT, "intent", "direction_owner"} == body.keys()
                and all(FIELD_CHECKS[key](value) for key, value in body.items()))
    if command == "submit" and body.get("intent") == "continue":
        return (fields | {"intent", "candidate", "artifact_sha256"} == body.keys()
                and all(FIELD_CHECKS[key](value) for key, value in body.items())
                and len(request_bytes(body)) <= MAX_REQUEST)
    optional = {"approve": {"require_signoff"}, "answer_preference": {CONSENT},
                "submit": {"question_id", "replace_requirement_ids", "withdraw_requirement_ids", "intent"}}.get(command, set())
    if not fields <= body.keys() <= fields | optional:
        return False
    values = ((key, value) for key, value in body.items()
              if not (command == "select" and key == "ticket_id" and value is None))
    if not all(FIELD_CHECKS[key](value) for key, value in values) or len(request_bytes(body)) > MAX_REQUEST:
        return False
    if command_uses_model_input(command, body) and body.get(CONSENT) is not True:
        return False
    if command == "answer_preference":
        return not body["question_id"].startswith("q-")
    if command == "submit" and "question_id" in body and not body["question_id"].startswith("q-"):
        return False
    if command == "submit" and "withdraw_requirement_ids" in body and (
            body.get("intent") != "change" or "question_id" in body or "replace_requirement_ids" in body):
        return False
    if command == "submit" and body.get("intent") == "supplement" and ("question_id" in body or "replace_requirement_ids" in body):
        return False
    if command == "extend_team_budget":
        return bool(body["additional_minutes"] or body["additional_roles"])
    return True


class OuterCanary:
    def __init__(self, profile, ui):
        key_path = profile.parent / "gateway.key"
        for path in (profile.parent, profile, key_path):
            if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
                raise ValueError("灰度配置必须由本人私有")
        data = json.loads(profile.read_text())
        self.port = data["board_port"]
        self.secret = key_path.read_text().strip()
        if type(self.port) is not int or not 1024 <= self.port <= 65535 or self.port == 8765:
            raise ValueError("灰度服务端口无效")
        if not re.fullmatch(r"[a-f0-9]{64}", self.secret):
            raise ValueError("灰度本机连接凭证无效")
        self.ui = ui
        self.origin = f"http://127.0.0.1:{self.port}"

    def _request(self, method, route, headers, body=None):
        timeout = 12 if route in (
            "/api/outer/team-options", "/api/outer/save_team_defaults",
            "/api/outer/runtime-status", "/api/outer/apply_steward_insight", "/api/tasks",
        ) else 5
        connection = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        ticket = client_ticket(self.secret, method, route)
        try:
            connection.request(method, route, body, {**headers, "X-Odyssey-Canary-Gateway": ticket})
            response = connection.getresponse()
            payload = response.read(MAX_RESPONSE + 1)
            if len(payload) > MAX_RESPONSE or response.status not in (200, 201, 400, 403, 404, 409, 422, 503):
                raise ValueError("灰度连接返回无效状态")
            proof = response_proof(self.secret, ticket.split(".")[0], response.status, payload)
            if not hmac.compare_digest(response.headers.get("X-Odyssey-Canary-Proof", "").encode(), proof.encode()):
                raise ValueError("灰度连接未能证明本机身份")
            return response.status, response.headers, payload
        finally:
            connection.close()

    def forward(self, handler, route, body=None):
        headers = {}
        try:
            status, session_headers, response = self._request("GET", "/api/session", headers)
            if status != 200:
                raise ValueError("灰度会话不可用")
            name = f"odyssey_session_{self.port}"
            cookie = SimpleCookie(session_headers["Set-Cookie"])[name].value
            headers["Cookie"] = f"{name}={cookie}"
            if body is not None:
                headers.update({"Content-Type": "application/json", "X-Odyssey-CSRF": json.loads(response)["csrf"],
                                "Origin": self.origin})
            status, result_headers, payload = self._request(
                "POST" if body is not None else "GET", route, headers,
                None if body is None else request_bytes(body))
            mime = result_headers.get("Content-Type", "").split(";", 1)[0]
            download = re.fullmatch(f"/api/tasks/{TICKET}/artifact", urlsplit(route).path)
            allowed = "application/octet-stream" if download and status == 200 else "application/json"
            if mime != allowed:
                raise ValueError("灰度连接返回无效内容")
            disposition = result_headers.get("Content-Disposition")
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            return handler.json_response({"error": "智能工单试点暂不可用，请在工单簿核对后重试"}, 503)
        result = [("Content-Disposition", disposition)] if allowed == "application/octet-stream" and disposition else []
        return handler.respond(payload, result_headers["Content-Type"], status, result)

    def _side_session(self):
        status, session_headers, response = self._request("GET", "/api/session", {})
        if status != 200:
            raise ValueError("灰度会话不可用")
        name = f"odyssey_session_{self.port}"
        cookie = SimpleCookie(session_headers["Set-Cookie"])[name].value
        csrf = json.loads(response)["csrf"]
        return {
            "Cookie": f"{name}={cookie}",
            "Content-Type": "application/json",
            "X-Odyssey-CSRF": csrf,
            "Origin": self.origin,
        }

    def stream(self, handler, ticket_id=None, *, max_ticks=180, poll_interval=1.0):
        """以 SSE 推送团队工单实时快照；每次回环读取均校验 HMAC 身份证明。"""
        if not OUTER_STREAM_SLOTS.acquire(blocking=False):
            return handler.json_response({"error": "实时工单连接已满，请稍后重试"}, 503)
        try:
            return self._stream(handler, ticket_id, max_ticks, poll_interval)
        except (OSError, HTTPException):
            # 对端断开或发送超时后，HTTP 请求线程和并发名额一并释放。
            return None
        finally:
            OUTER_STREAM_SLOTS.release()

    def _stream(self, handler, ticket_id, max_ticks, poll_interval):
        expires = time.monotonic() + 180
        try:
            headers = self._side_session()
            status, _hdrs, first_drafts = self._request("GET", "/api/outer", {"Cookie": headers["Cookie"]})
            if status != 200:
                raise ValueError("灰度列表暂不可用")
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            return handler.json_response({"error": "智能工单实时进度暂不可用，请稍后重试"}, 503)

        handler.close_connection = True
        if getattr(handler, "connection", None) is not None:
            handler.connection.settimeout(10)
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Cross-Origin-Resource-Policy", "same-origin")
        handler.send_header("X-Accel-Buffering", "no")
        handler.send_header("Connection", "close")
        handler.end_headers()

        last_digest = None
        idle_ticks = 0
        sequence = 0
        cached_first = first_drafts
        try:
            for _ in range(max_ticks):
                if time.monotonic() >= expires:
                    break
                if cached_first is not None:
                    drafts_bytes = cached_first
                    cached_first = None
                else:
                    status, _hdrs, drafts_bytes = self._request("GET", "/api/outer", {"Cookie": headers["Cookie"]})
                    if status == 403:
                        headers = self._side_session()
                        status, _hdrs, drafts_bytes = self._request("GET", "/api/outer", {"Cookie": headers["Cookie"]})
                    if status != 200:
                        break
                payload = json.loads(drafts_bytes)
                if not isinstance(payload, dict) or (
                        payload.get("enabled") is True and not isinstance(payload.get("drafts"), list)):
                    break
                if ticket_id:
                    body = request_bytes({"ticket_id": ticket_id})
                    t_status, _th, t_bytes = self._request("POST", "/api/outer/get", headers, body)
                    if t_status == 403:
                        headers = self._side_session()
                        t_status, _th, t_bytes = self._request("POST", "/api/outer/get", headers, body)
                    if t_status == 200:
                        ticket = json.loads(t_bytes)
                        if not isinstance(ticket, dict) or ticket.get("id") != ticket_id:
                            break
                        payload["ticket"] = ticket
                    elif t_status in (400, 404, 409, 422):
                        error = json.loads(t_bytes)
                        payload["ticket_error"] = error.get("error", "工单暂不可读") if isinstance(error, dict) else "工单暂不可读"
                    else:
                        break
                encoded = request_bytes(payload)
                if len(encoded) > MAX_RESPONSE:
                    break
                digest = hashlib.sha256(OUTER_ELAPSED_FIELDS.sub(rb'\g<1>0', encoded)).digest()
                if digest != last_digest:
                    # 签名侧读的完整快照只用于判断变化，浏览器收到重读通知。
                    sequence += 1
                    hint = {"enabled": payload.get("enabled") is True, "drafts": [], "change": sequence}
                    if ticket_id and "ticket" in payload:
                        hint["ticket"] = {"id": ticket_id}
                    handler.wfile.write(b"event: snapshot\ndata: " + request_bytes(hint) + b"\n\n")
                    handler.wfile.flush()
                    last_digest = digest
                    idle_ticks = 0
                else:
                    idle_ticks += 1
                    if idle_ticks >= 15:
                        handler.wfile.write(b": keepalive\n\n")
                        handler.wfile.flush()
                        idle_ticks = 0
                time.sleep(poll_interval)
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            pass

    def post(self, handler, route, body):
        if not isinstance(body, dict):
            return handler.json_response({"error": "工单请求格式无效"}, 400)
        if route == "/api/tasks":
            if body == FIXTURE:
                return self.forward(handler, "/api/tasks", SYNTHETIC_ORDER)
            if body == TEAM_FIXTURE:
                return self.forward(handler, "/api/tasks", TEAM_ORDER)
            pure_agy_roles = (isinstance(body.get("team_roles"), dict)
                              and all(isinstance(c, dict) and c.get("runtime") in ("antigravity-cli", "deterministic")
                                      for c in body["team_roles"].values())
                              and len(body["team_roles"]) >= 8)
            pure_agy = pure_agy_roles and body.get(GOOGLE_CONSENT) is True
            if body.get(CONSENT) is not True and not pure_agy:
                msg = (
                    "请先确认同意将本次工单文字发送给 Google Antigravity"
                    if pure_agy_roles else
                    "请先确认同意将本次工单文字发送给 Codex"
                )
                return handler.json_response({"error": msg}, 409)
            if not valid_custom_order(body):
                return handler.json_response({"error": "智能工单填写内容或请求格式无效"}, 400)
            return self.forward(handler, "/api/tasks", body)
        command = route.removeprefix(PREFIX)
        if command == route or not valid_command(command, body):
            return handler.json_response({"error": "请核对工单版本、提交内容及模型发送授权"}, 400)
        if command in {"decision_board", "decision_board_submit"} and urlsplit(handler.path).query:
            return handler.json_response({"error": "确认决策板不接受查询参数"}, 400)
        return self.forward(handler, "/api/outer/" + command, body)

    def get(self, handler, route):
        if route in ASSETS:
            path = self.ui / ASSETS[route]
            mime = MIMES[path.suffix]
            if mime.startswith("text/"):
                mime += "; charset=utf-8"
            return handler.respond(path.read_bytes(), mime)
        if not handler.session():
            return handler.json_response({"error": "会话已过期，请刷新"}, 403)
        query = urlsplit(handler.path).query
        if len(query) > 4096:
            return handler.json_response({"error": "灰度工单查询参数过长"}, 400)
        suffix = "?" + query if query else ""
        endpoint = route.removeprefix(PREFIX)
        if endpoint == "team-options":
            return self.forward(handler, "/api/outer/team-options")
        if endpoint == "team-stats":
            try:
                days = query_value(query, "days")
                if days is not None and (not matches(r"[0-9]{1,3}", days) or not 1 <= int(days) <= 365):
                    raise ValueError
            except ValueError:
                return handler.json_response({"error": "统计天数须在 1 至 365 之间"}, 400)
            return self.forward(handler, "/api/outer/team-stats" + (f"?days={days}" if days is not None else ""))
        if endpoint == "templates":
            if query:
                return handler.json_response({"error": "工单模板查询不接受额外参数"}, 400)
            return self.forward(handler, "/api/outer/templates")
        if endpoint == "runtime-status":
            if query:
                return handler.json_response({"error": "双 CLI 状态查询不接受额外参数"}, 400)
            return self.forward(handler, "/api/outer/runtime-status")
        if endpoint == "agy-status":
            if query:
                return handler.json_response({"error": "AGY 状态查询不接受额外参数"}, 400)
            return self.forward(handler, "/api/outer/agy-status")
        if endpoint == "steward-insights":
            if query:
                return handler.json_response({"error": "管家复盘查询不接受额外参数"}, 400)
            return self.forward(handler, "/api/outer/steward-insights")
        if endpoint == "stream":
            try:
                ticket_id = query_value(query, "ticket_id")
            except ValueError:
                return handler.json_response({"error": "工单实时进度查询参数无效"}, 400)
            if ticket_id is not None and not matches(TICKET, ticket_id):
                return handler.json_response({"error": "工单编号无效"}, 400)
            return self.stream(handler, ticket_id)
        if endpoint == "drafts":
            return self.forward(handler, "/api/outer")
        if endpoint == "tasks" or re.fullmatch(f"tasks/{TICKET}/(?:artifact|draft-preview)", endpoint):
            return self.forward(handler, "/api/" + endpoint + suffix)
        return handler.json_response({"error": "灰度工单接口不存在"}, 404)
