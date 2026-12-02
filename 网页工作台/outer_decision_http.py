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
