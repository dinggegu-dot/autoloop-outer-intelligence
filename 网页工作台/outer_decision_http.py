"""工作台只读决策板和本人澄清绑定。"""
import asyncio
import re
import secrets
import threading
import time

from workbench import Problem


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


def blind_ticket(ticket):
    contract = ticket.get('acceptance_contract') or {}
    if ticket.get('blind_review') or ticket.get('blind_status') or ticket.get('blind_history'):
        return True
    return any(
        isinstance(item, dict) and item.get('verifier_id') == 'blind-projection'
        for item in contract.get('criteria') or ()
    )


class DecisionBoards:
    max_boards = 64
    ttl_seconds = 15 * 60

    def __init__(self):
        self.lock = threading.Lock()
        self.records = {}
        self.planning = set()
        self.planning_slots = threading.BoundedSemaphore(4)

    @staticmethod
    def ticket_context(workbench, ticket_id, revision):
        from outer_channels import OWNER

        ticket = workbench.outer().get(ticket_id, OWNER)
        if blind_ticket(ticket):
            raise Problem('此工单请在原单使用匿名评阅流程', 409)
        question = (ticket.get('question') or {}).get('question_id')
        if ticket.get('revision') != revision or ticket.get('status') != 'AWAITING_CLARIFICATION' or not question:
            raise Problem('原工单澄清已变化，请刷新后重试', 409)
        original = ticket.get('original_request') or {}
        goal = original.get('goal') or original.get('text')
        acceptance = original.get('acceptance', '')
        if not isinstance(goal, str) or not goal.strip() or not isinstance(acceptance, str):
            raise Problem('工单原话暂不可用，请直接答复原单', 409)
        return (revision, question), goal, acceptance

    def prune(self):
        now = time.monotonic()
        for key, entry in tuple(self.records.items()):
            if entry['expires'] <= now:
                del self.records[key]

    def handle(self, workbench, scope, command, body):
        if command == 'decision_board':
            return self.generate(workbench, scope, body)
        return self.confirm(workbench, scope, body)

    def generate(self, workbench, scope, body):
        from superagent.agy_sdk.agents import SuperAgentOrchestrator
        from superagent.agy_sdk.confirmation_funnel import project_decision_board_for_feishu

        ticket_id, revision = body['ticket_id'], body['revision']
        round_index = body.get('round_index', 1)
        key = (scope, ticket_id)
        context, goal, acceptance = self.ticket_context(workbench, ticket_id, revision)
        with self.lock:
            self.prune()
            previous = self.records.get(key)
            if round_index == 2 and (not previous or previous['context'] != context or not previous['round_one']):
                raise Problem('请先完成第一轮决策板', 409)
            if key in self.planning or not self.planning_slots.acquire(blocking=False):
                raise Problem('确认决策板正在整理，请稍后重试', 409)
            self.planning.add(key)
        try:
            plan = asyncio.run(SuperAgentOrchestrator().plan_ticket(
                ticket_id=ticket_id,
                ticket_revision=revision,
                goal_text=goal,
                acceptance_text=acceptance,
                round_index=round_index,
                use_live_sdk=False,
                allow_model_input=False,
                backend='deterministic',
            ))
            board = plan.decision_board.to_dict()
            board['board_id'] = 'board-' + secrets.token_hex(16)
            current, _, _ = self.ticket_context(workbench, ticket_id, revision)
            with self.lock:
                if current != context:
                    raise Problem('原工单澄清已变化，请刷新后重试', 409)
                self.prune()
                if round_index == 2 and self.records.get(key) is not previous:
                    raise Problem('第一轮决策板已过期，请重新整理', 409)
                self.records.pop(key, None)
                if len(self.records) >= self.max_boards:
                    self.records.pop(next(iter(self.records)))
                self.records[key] = {
                    'context': context,
                    'expires': time.monotonic() + self.ttl_seconds,
                    'board': board,
                    'round_one': previous['round_one'] if round_index == 2 else None,
                }
            return {
                'ok': True,
                'mandate_tier': plan.mandate_tier,
                'board': board,
                'dag': plan.dag.to_dict(),
                'feishu_projection': project_decision_board_for_feishu(board),
            }
        finally:
            with self.lock:
                self.planning.remove(key)
                self.planning_slots.release()

    def confirm(self, workbench, scope, body):
        from superagent.agy_sdk.confirmation_funnel import apply_decision_board_answers

        with self.lock:
            self.prune()
            for key, entry in self.records.items():
                board = entry['board']
                if key[0] == scope and board and board['board_id'] == body['board_id']:
                    break
            else:
                raise Problem('确认决策板已过期或不存在，请重新生成', 404)
            if key in self.planning:
                raise Problem('确认决策板正在整理，请稍后重试', 409)
            ticket_id = key[1]
            context, _, _ = self.ticket_context(workbench, ticket_id, entry['context'][0])
            if context != entry['context']:
                raise Problem('原工单澄清已变化，请刷新后重试', 409)
            selections, notes = body.get('selections', {}), body.get('custom_notes', {})
            questions = {q['question_id']: q for q in board['load_bearing_questions']}
            recommended = body['use_all_recommended']
            note_keys = {qid for qid, q in questions.items() if q.get('allow_custom_note') is not False}
            if (not notes.keys() <= note_keys or (not recommended and selections.keys() != questions.keys())
                    or any(value not in {o['id'] for o in questions[qid]['options']}
                           for qid, value in selections.items())):
                raise Problem('请选择当前确认决策板的选项及补充说明')
            try:
                result = apply_decision_board_answers(
                    board, use_all_recommended=recommended, selections=selections, custom_notes=notes,
                ).to_dict()
            except ValueError:
                raise Problem('请选择当前确认决策板的选项及补充说明') from None
            entry['board'] = None
            if board['round_index'] == 1 and board['deferred_question_count']:
                entry['round_one'] = result
                return {'ok': True, 'next_round_index': 2}
            if previous := entry['round_one']:
                result['answers'] = {**previous['answers'], **result['answers']}
                result['custom_notes'] = {**previous['custom_notes'], **result['custom_notes']}
                result['accepted_assumptions'] = list(dict.fromkeys(
                    previous['accepted_assumptions'] + result['accepted_assumptions']))
                result['used_all_recommended'] = previous['used_all_recommended'] and recommended
                result['formatted_clarification_text'] = '\n'.join(dict.fromkeys(
                    previous['formatted_clarification_text'].splitlines()
                    + result['formatted_clarification_text'].splitlines()
                ))
            del self.records[key]
            return {'ok': True, 'confirmed': result}


_AGY_PILOT_SLOTS = threading.BoundedSemaphore(1)


def valid_agy_pilot_request(body):
    if not isinstance(body, dict):
        return False
    if set(body.keys()) != {'ticket_id', 'revision', 'mode', 'allow_model_input', 'confirm_live_antigravity'}:
        return False
    return (
        isinstance(body['ticket_id'], str)
        and re.fullmatch(r'wb-[a-f0-9]{32}', body['ticket_id']) is not None
        and type(body['revision']) is int and 0 <= body['revision'] <= 2**53 - 1
        and body['mode'] in ('contrast', 'four_agents')
        and body['allow_model_input'] is True
        and body['confirm_live_antigravity'] is True
    )


def run_agy_live_pilot(workbench, body, *, server_port):
    """隔离试点专属：在非 8765 隔离实例中经双钥匙确认后，用免 Key agy CLI 实跑对比或四核编排。"""
    if not getattr(workbench, 'agy_live_pilot', False) or server_port == 8765:
        raise Problem('当前实例未启用 Antigravity 隔离试单', 404)
    from outer_channels import OWNER
    from superagent.outer_intake import operator_kind
    if operator_kind.get() != 'owner':
        raise Problem('Antigravity 隔离试单仅限本人会话触发', 403)
    if not valid_agy_pilot_request(body):
        raise Problem('Antigravity 试单参数无效，需要明确授权本次模型输入与实时隔离运行')
    ticket_id, revision, mode = body['ticket_id'], body['revision'], body['mode']
    ticket = workbench.outer().get(ticket_id, OWNER)
    if ticket.get('needs_model_consent'):
        raise Problem('请先在原单核对并授权发送原话', 409)
    _ctx, goal, acceptance = DecisionBoards.ticket_context(workbench, ticket_id, revision)
    if not _AGY_PILOT_SLOTS.acquire(blocking=False):
        raise Problem('已有 Antigravity 试单正在运行，请稍后重试', 409)
    try:
        from superagent.agy_sdk.agents import StewardAnalyzer, SuperAgentOrchestrator, synthesize_horizontal_dag
        from superagent.agy_sdk.cli_backend import AgyCliBackend, AgyCliError
        from superagent.agy_sdk.schemas import ShadowVerifyReport
        from superagent.agy_sdk.spec_contrast import run_parallel_spec_contrast

        cli = AgyCliBackend(live_boundary_approved=True, blocked_ports=(8765, int(server_port)))

        async def _execute():
            if mode == 'contrast':
                contrast = await run_parallel_spec_contrast(
                    '核心实现架构与演进路线',
                    {
                        'goal_text': goal,
                        'acceptance_text': acceptance,
                        'recon_summary': '隔离工作台试单（仅基于本单原话与验收条件）',
                        'constraints': '优先最小改动、可回退与低风险边界',
                    },
                    backend='agy_cli',
                    cli_backend=cli,
                    allow_model_input=True,
                    timeout_seconds=90.0,
                )
                return {
                    'ok': True,
                    'mode': 'contrast',
                    'ticket_id': ticket_id,
                    'revision': revision,
                    'blocked_ports': list(cli.blocked_ports),
                    'contrast': contrast.to_dict(),
                }

            router_receipt = await cli.run_super_router_triage(
                goal_text=goal,
                acceptance_text=acceptance,
                recon_summary='隔离工作台试单',
                allow_model_input=True,
                timeout_seconds=90.0,
            )
            dag = synthesize_horizontal_dag(
                ticket_id=ticket_id, goal_text=goal, contrast_mode='spec_slice_parallel',
            )

            async def _host_verify(d, package_results, prewarm_checks, _bridge):
                missing = [pkg.package_id for pkg in d.packages if pkg.package_id not in package_results]
                if missing:
                    return ShadowVerifyReport(
                        passed=False,
                        prewarm_checks_ready=prewarm_checks,
                        evidence_summary=f'缺少工作包回执：{", ".join(missing)}',
                    )
                for pkg in d.packages:
                    res = package_results[pkg.package_id]
                    pkg.validate_reported_files(res.get('artifacts_planned') or [])
                return ShadowVerifyReport(
                    passed=True,
                    prewarm_checks_ready=prewarm_checks,
                    evidence_summary=f'宿主已独立核对 {len(package_results)}/{len(d.packages)} 个工作包写域边界与结构化回执。',
                )

            orchestration = await SuperAgentOrchestrator().execute_with_agy_cli(
                ticket_id=ticket_id,
                goal_text=goal,
                dag=dag,
                allow_model_input=True,
                cli_backend=cli,
                worker_timeout=120.0,
                verifier_run_fn=_host_verify,
            )
            steward_insights = await StewardAnalyzer.distill_insights_with_agy_cli(
                allow_model_input=True,
                return_annotations=[],
                pr_audit_comments=[],
                cli_backend=cli,
                timeout_seconds=90.0,
            )
            return {
                'ok': True,
                'mode': 'four_agents',
                'ticket_id': ticket_id,
                'revision': revision,
                'blocked_ports': list(cli.blocked_ports),
                'super_router': router_receipt.to_dict(),
                'orchestration': orchestration.to_dict(),
                'steward_insights': [item.to_dict() for item in steward_insights],
            }

        try:
            return asyncio.run(_execute())
        except AgyCliError as error:
            raise Problem(str(error), 503) from None
    finally:
        _AGY_PILOT_SLOTS.release()
