"""全 GPT 内层的授权配置和向后兼容的原单读取。"""
from datetime import datetime, timezone

from workbench import is_blind_goal
from superagent.team_profiles import LEGACY_TEAM as PROFILE, ROLE_LABELS

MIN_REPAIR_ASSIGNMENT_SECONDS = 75
TEAM_ROLE_MIN_SECONDS = 8
TEAM_RUN_RESERVE_SECONDS = 3
# 派工使用整秒，并为装载封存文件的开销留出余量。
MIN_TEAM_ASSIGNMENT_SECONDS = TEAM_ROLE_MIN_SECONDS + TEAM_RUN_RESERVE_SECONDS + 1
ADAPTIVE_REVIEW = 'adaptive_review'
TEAM_REVIEW_MODES = ('review', 'review_and_decide', ADAPTIVE_REVIEW)
PREFERENCE_REVIEW_MODES = ('review_and_decide', ADAPTIVE_REVIEW)
EXECUTION_PHASES = ('plan','replan','execute','repair','review','coordinate','package','assemble')

def profile(state):
    return ((state.get('outer') or {}).get('mandate') or {}).get('execution_profile')


def role_limit(state):
    mandate = ((state.get('outer') or {}).get('mandate') or {})
    return mandate.get('team_role_limit', PROFILE['max_roles_per_ticket'])


def public_preference(state, status, *, brief=False):
    if status != 'awaiting_preference' or not profile(state):
        return None
    record = state.get('pending_preference')
    if not record or record.get('answer') is not None:
        return None
    keys = ['id', 'revision', 'prompt', 'created_at', 'step', 'requires_option', 'decision_kind']
    if not brief:
        keys += ['candidate_digest', 'options', 'draft_sha256', 'recommended_option_id']
    public = {key: record[key] for key in keys if key in record}
    handoff = state.get('team_pending_handoff') or {}
    if (not brief and record.get('requires_option') and record.get('draft_sha256')
            and record.get('assignment') == handoff.get('source_assignment')
            and record['draft_sha256'] == handoff.get('base_sha256')):
        instruction = handoff.get('handoff', {}).get('instruction', {})
        variants = (instruction.get('handoff_scope') or {}).get('variants', [])
        modes = {variant['option_id']:variant['mode'] for variant in variants if variant['mode'] in ('keep','edit')}
        if modes:
            public['options'] = [dict(option, mode=modes[option['id']]) if option['id'] in modes else option
                                 for option in record['options']]
    return public


def observation_stale(state):
    return any(row.get('state') in ('pending','dispatched') and row.get('transport') == 'unknown'
               for row in state.get('assignments', []))


def _parse_iso_seconds(stamp):
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        dt = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, OverflowError):
        return None


def public_live_activity(task):
    """提取当前正在执行的团队角色、已运行耗时与最近完成检查，供 SSE 实时进度区展示。"""
    if not isinstance(task, dict):
        return None
    state = task.get('goal_execution') or {}
    if not state.get('outer'):
        return None
    blind = is_blind_goal(task)
    status = task.get('status')
    assignments = state.get('assignments') or []
    active_assignments = [row for row in assignments if row.get('state') in ('pending', 'dispatched')]
    current_assignment = active_assignments[-1] if active_assignments else (assignments[-1] if assignments else None)
    active = status in ('created', 'queued', 'planning', 'executing', 'reviewing') or bool(active_assignments)
    phase = (current_assignment or {}).get('phase') or state.get('stage') or task.get('phase')
    if phase not in EXECUTION_PHASES:
        phase = None

    # 识别当前活跃或最近一次角色调用（盲评未解锁前隐藏具体模型与运行器）
    all_calls = [] if blind else [call for row in assignments for call in (row.get('role_calls') or [])]
    active_call = None
    if current_assignment and not blind:
        for call in reversed(current_assignment.get('role_calls') or []):
            if call.get('status') == 'reserved':
                active_call = call
                break
    latest_completed = next((call for call in reversed(all_calls) if call.get('status') == 'completed'), None)

    role = None
    runtime = None
    model = None
    effort = None
    started_at = None
    if not blind:
        source_call = active_call or (latest_completed if active else None)
        if source_call:
            role = source_call.get('role')
            runtime = source_call.get('runtime')
            model = source_call.get('model') or source_call.get('requested_model')
            effort = source_call.get('effort')
            started_at = source_call.get('reserved_at')
            if not started_at and isinstance(source_call.get('started_ns'), int) and source_call['started_ns'] > 0:
                started_at = datetime.fromtimestamp(source_call['started_ns'] / 1e9, tz=timezone.utc).isoformat(timespec='seconds')
        elif active and phase:
            # 派工尚未预留角色或处于 review/plan/coordinate 阶段时给出语义角色
            role_by_phase = {'plan': 'lead', 'replan': 'lead', 'execute': 'implementer',
                             'repair': 'implementer', 'review': 'reviewer', 'coordinate': 'lead'}
            role = role_by_phase.get(phase)
            prof = profile(state)
            if prof and role:
                runtime = (prof.get('role_runtimes') or {}).get(role, prof.get('runtime'))
                model = (prof.get('roles') or {}).get(role)
                effort = (prof.get('efforts') or {}).get(role)

    if not blind and not started_at and current_assignment:
        started_at = current_assignment.get('dispatched_at') or current_assignment.get('created_at')
    if not blind and not started_at:
        started_at = task.get('updated_at') or task.get('created_at')

    now_ts = datetime.now(timezone.utc).timestamp()
    started_ts = _parse_iso_seconds(started_at)
    role_elapsed = max(0, int(now_ts - started_ts)) if (active and started_ts is not None) else 0
    total_elapsed = int(task.get('elapsed_seconds') or 0)

    # 提取最近刚完成的一项检查 / 步骤 / 角色回执
    latest_check = None
    validation = state.get('validation') or {}
    checks = validation.get('checks') or []
    if checks and not blind:
        passed_count = sum(1 for row in checks if row.get('status') == 'PASS' or row.get('passed') is True)
        failed_row = next((row for row in checks if row.get('status') != 'PASS' and row.get('passed') is not True), None)
        latest_check = {
            'kind': 'validation',
            'status': 'PASS' if validation.get('passed') else 'FAIL',
            'label': (f'独立验收 {passed_count}/{len(checks)} 项通过'
                      if validation.get('passed')
                      else f"验收未通过：{failed_row.get('description') or failed_row.get('id') or '必需项'}"
                      if failed_row else f'独立验收 {passed_count}/{len(checks)} 项通过'),
        }
    elif not blind and latest_completed:
        verify_items = latest_completed.get('verify') or []
        sandbox_items = latest_completed.get('sandbox_verifications') or []
        if sandbox_items:
            ok = sum(1 for item in sandbox_items if item.get('status') == 'completed')
            latest_check = {
                'kind': 'sandbox_verify',
                'status': 'PASS' if ok == len(sandbox_items) else 'FAIL',
                'label': f'沙箱受控自测 {ok}/{len(sandbox_items)} 项通过',
            }
        elif verify_items:
            latest_check = {'kind': 'role_verify', 'status': 'completed', 'label': str(verify_items[-1])[:120]}
        elif latest_completed.get('summary'):
            label_role = ROLE_LABELS.get(latest_completed.get('role'), latest_completed.get('role') or '角色')
            latest_check = {'kind': 'role_done', 'status': 'completed',
                            'label': f'{label_role}已完成：{str(latest_completed["summary"])[:100]}'}

    fast_repairs = [entry for entry in (state.get('decisions') or []) if entry.get('kind') == 'local_fast_repair']
    return {
        'active': bool(active),
        'status': 'running' if active_call or (current_assignment and current_assignment.get('state') == 'dispatched')
                  else ('queued' if active else 'idle'),
        'phase': phase,
        'role': role,
        'role_label': ROLE_LABELS.get(role, role) if role else None,
        'runtime': runtime,
        'model': model,
        'effort': effort,
        'started_at': started_at,
        'role_elapsed_seconds': None if blind else role_elapsed,
        'total_elapsed_seconds': total_elapsed,
        'latest_check': latest_check,
        'completed_roles': None if blind else sum(1 for call in all_calls if call.get('status') == 'completed'),
        'total_role_limit': role_limit(state) if not blind and profile(state) else None,
        'local_fast_repairs': None if blind else len(fast_repairs),
        'blind_redacted': bool(blind),
    }


def public_progress(task):
    state = task.get('goal_execution') or {}
    status = task.get('status')
    active = [row for row in state.get('assignments', []) if row.get('state') in ('pending','dispatched')]
    phases = {row['phase'] for row in active if row.get('phase')}
    phase = next(iter(phases)) if len(phases) == 1 else state.get('stage') or task.get('phase')
    if phase not in EXECUTION_PHASES:
        phase = None
    repair_status = None
    if (not is_blind_goal(task) and status in ('queued','executing') and phase in ('execute','repair')
            and not observation_stale(state)):
        assignment = next((row for row in reversed(active)
                           if row.get('state') == 'dispatched' and row.get('inner_repairs')), {})
        pending = (state.get('team_pending_repair') or {}).get('repair_record') or {}
        observed = (assignment.get('inner_repairs') or [pending])[-1].get('status')
        if observed in ('repairing','rechecking','waiting','waiting_review'):
            repair_status = observed
    return dict(execution_phase=phase, inner_repair_status=repair_status,
                live_activity=public_live_activity(task))


def public_coordination_decision(task):
    state = task.get('goal_execution') or {}
    recent = {entry.get('kind'): entry for entry in state.get('decisions', [])[-2:]}
    if task.get('status') != 'blocked' or recent.keys() != {'coordinated','blocked'}:
        return None
    proposal = recent['coordinated'].get('proposal') or {}
    if proposal.get('action') not in ('REQUEST_APPROVAL','BLOCKED'):
        return None
    if recent['blocked'].get('reason') != proposal.get('reason'):
        return None
    fields = ('action',) if is_blind_goal(task) else ('action','reason','plan_change','remaining_risk')
    return {key: proposal[key] for key in fields if key in proposal}


def public_role_activity(assignment, *, blind):
    calls = assignment.get('role_calls', [])
    purposes = {}
    if (not blind and assignment.get('phase') == 'execute' and assignment.get('team_review_mode') in TEAM_REVIEW_MODES
            and not assignment.get('team_handoff_continuation') and not assignment.get('repair_continuation')):
        for sequence, role, writable, purpose in (
                (1,'lead',False,'lead_plan'), (2,'advisor',False,'advisor_plan'),
                (3,'lead',True,'plan_comparison')):
            if len(calls) < sequence:
                break
            call = calls[sequence - 1]
            if ((call.get('sequence'), call.get('role'), call.get('writable')) != (sequence, role, writable)
                    or call.get('status') != 'completed' or call.get('action') != 'done'
                    or not call.get('summary')):
                break
            purposes[sequence] = dict(purpose=purpose, step=assignment.get('step'))
    return [dict(call, assignment=assignment['id'], **purposes.get(call.get('sequence'), {})) for call in calls]


def project(task, *, blind_review=None):
    state = task.get('goal_execution') or {}
    blind = is_blind_goal(task)
    candidate = (state.get('artifact_reviews') or [{}])[-1]
    review = blind_review or {}
    current_locked = (review.get('status') == 'locked' and review.get('current') is True
                      and task.get('status') == 'awaiting_artifact_review' and candidate.get('state') == 'pending'
                      and review['candidate'] == candidate['assignment']
                      and review['artifact_sha256'] == candidate['artifact_sha256'])
    if blind and task.get('status') != 'completed' and not current_locked:
        # 锁票仅打开同一待签收候选的历史，退回后的下一版继续保护。
        state.pop('team_pending_repair', None)
        for assignment in state.get('assignments', []):
            assignment.pop('inner_repairs', None)
            assignment.pop('repair_continuation', None)
            report = assignment.get('report') or {}
            report.pop('repair_review_pending', None)
    if not profile(state):
        return task
    task['pending_preference'] = public_preference(state, task['status'])
    task['active_candidate'] = state.get('active_candidate')
    task['observation_stale'] = observation_stale(state)
    task['team_activity'] = [call for assignment in state['assignments']
                             for call in public_role_activity(assignment, blind=blind)]
    return task
