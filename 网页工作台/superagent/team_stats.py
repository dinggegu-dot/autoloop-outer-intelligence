"""本机团队工单近 30 天表现复盘统计。只汇总纯数值与模型分工，不读取原件或秘密。"""
from datetime import datetime, timedelta, timezone
import json

from superagent.goal_blind_ledger import has_locked_delivery
from superagent.team_profiles import ANTIGRAVITY, CODEX, ROLE_LABELS
from workbench import is_blind_goal, now


def _parse_time(stamp):
    if not isinstance(stamp, str) or not stamp:
        return None
    try:
        dt = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _short_model_name(model):
    if not isinstance(model, str) or not model:
        return '默认模型'
    friendly = {
        'gpt-6.2-sol': 'GPT‑6.2 Sol',
        'gpt-6.2-astra': 'GPT‑6.2 Astra',
        'gpt-6.1-terra': 'GPT‑6.1 Terra',
        'gemini-4-neon': 'Gemini 4 Neon',
        'gemini-4-carbon': 'Gemini 4 Carbon',
        'gemini-4-hydrogen': 'Gemini 4 Hydrogen',
        'claude-sonnet-5-5': 'Claude Sonnet 5.5',
        'claude-opus-5-5': 'Claude Opus 5.5',
    }
    return friendly.get(model, model)


def _combo_descriptor(task):
    state = task.get('goal_execution') or {}
    mandate = (state.get('outer') or {}).get('mandate') or {}
    prof = mandate.get('execution_profile')
    if isinstance(prof, dict) and isinstance(prof.get('roles'), dict):
        roles = prof['roles']
        runtimes = prof.get('role_runtimes') or {}
        default_rt = prof.get('runtime') or CODEX
        role_map = {
            role: {
                'model': roles[role],
                'runtime': runtimes.get(role, default_rt),
            }
            for role in sorted(roles)
        }
        key = '|'.join(f"{r}:{info['runtime']}:{info['model']}" for r, info in role_map.items())
        unique_models = []
        for role in ('lead', 'implementer', 'advisor', 'design_advisor', 'reviewer'):
            if role in roles:
                name = _short_model_name(roles[role])
                if name not in unique_models:
                    unique_models.append(name)
        used_runtimes = sorted({info['runtime'] for info in role_map.values()})
        label = ' + '.join(unique_models) if unique_models else '团队默认小队'
        if ANTIGRAVITY in used_runtimes:
            label += '（含 Antigravity）'
        return key, label, used_runtimes, {r: info['model'] for r, info in role_map.items()}
    model = mandate.get('execution_model') or 'gpt-6.2-sol'
    return f"single:{CODEX}:{model}", f"单线 · {_short_model_name(model)}", [CODEX], {'implementer': model}


def _repair_rounds(task):
    state = task.get('goal_execution') or {}
    assignments = state.get('assignments') or []
    inner_repairs = sum(
        1 for row in assignments for rep in (row.get('inner_repairs') or [])
        if rep.get('status') not in ('kept', 'cancelled')
    )
    returned_reviews = sum(
        1 for rev in (state.get('artifact_reviews') or []) if rev.get('state') == 'returned'
    )
    fast_repairs = sum(
        1 for dec in (state.get('decisions') or []) if dec.get('kind') == 'local_fast_repair'
    )
    repair_assignments = sum(1 for row in assignments if row.get('phase') == 'repair')
    return max(int(state.get('repairs') or 0), repair_assignments, fast_repairs) + inner_repairs + returned_reviews


def _token_totals(task):
    state = task.get('goal_execution') or {}
    total_tokens = 0
    reported_calls = 0
    total_calls = 0
    role_entries = []
    for assignment in state.get('assignments') or []:
        role_calls = assignment.get('role_calls') or []
        if role_calls:
            for call in role_calls:
                total_calls += 1
                usage = call.get('usage') or {}
                tokens = usage.get('total_tokens')
                if type(tokens) is int and tokens >= 0:
                    total_tokens += tokens
                    reported_calls += 1
                else:
                    tokens = None
                duration_ms = None
                started_ns, ended_ns = call.get('started_ns'), call.get('ended_ns')
                if isinstance(started_ns, int) and isinstance(ended_ns, int) and ended_ns >= started_ns > 0:
                    duration_ms = (ended_ns - started_ns) / 1e6
                role_entries.append({
                    'role': call.get('role') or 'unknown',
                    'model': call.get('model') or call.get('requested_model') or 'unknown',
                    'runtime': call.get('runtime') or CODEX,
                    'completed': call.get('status') == 'completed',
                    'duration_ms': duration_ms,
                    'tokens': tokens,
                })
        else:
            report = assignment.get('report') or {}
            evidence = report.get('evidence') or {}
            usage = evidence.get('usage') or {}
            if evidence:
                total_calls += 1
                tokens = usage.get('total_tokens')
                if type(tokens) is int and tokens >= 0:
                    total_tokens += tokens
                    reported_calls += 1
    return total_tokens, reported_calls, total_calls, role_entries


def _visible_tasks(store, cutoff, actor):
    with store.connect() as db:
        db.execute('BEGIN')
        ledger = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='goal_blind_reviews'").fetchone()
        if actor is None:
            rows = db.execute('SELECT body, updated_at FROM tasks')
        else:
            rows = db.execute("""SELECT t.body, t.updated_at FROM tasks t JOIN outer_tickets d ON t.id=d.id
                                 WHERE d.actor=? AND d.tenant='default'""", (actor,))
        for row in rows:
            try:
                task = json.loads(row['body'])
            except (ValueError, TypeError):
                continue
            if not isinstance(task, dict):
                continue
            state = task.get('goal_execution')
            if not isinstance(state, dict) or not state.get('outer'):
                continue
            stamp = (_parse_time(task.get('updated_at')) or _parse_time(task.get('created_at'))
                     or _parse_time(row['updated_at']))
            if stamp is None or stamp < cutoff:
                continue
            if is_blind_goal(task) and (not ledger or not has_locked_delivery(db, task)):
                continue
            yield task, state


def compute_team_stats(store, *, days=30, actor=None):
    """统计本机近 N 天目标/团队工单的一次通过率、平均耗时、返修次数与已上报 Token。"""
    window = max(1, min(365, int(days)))
    cutoff = datetime.now(timezone.utc) - timedelta(days=window)
    combo_buckets = {}
    role_buckets = {}
    total_tickets = 0
    completed_tickets = 0
    first_pass_tickets = 0
    elapsed_samples = []
    repair_samples = []
    total_tokens = 0
    token_reported_calls = 0
    total_role_calls = 0
    local_fast_repairs_saved = 0

    for task, state in _visible_tasks(store, cutoff, actor):
        total_tickets += 1
        completed = task.get('status') == 'completed'
        repairs = _repair_rounds(task)
        first_pass = completed and repairs == 0
        elapsed = task.get('elapsed_seconds')
        elapsed_val = elapsed if type(elapsed) in (int, float) and 0 <= elapsed <= 10**12 else None
        tokens, rep_calls, all_calls, role_entries = _token_totals(task)
        fast_saved = sum(1 for dec in (state.get('decisions') or []) if dec.get('kind') == 'local_fast_repair')

        if completed:
            completed_tickets += 1
        if first_pass:
            first_pass_tickets += 1
        if elapsed_val is not None:
            elapsed_samples.append(elapsed_val)
        repair_samples.append(repairs)
        total_tokens += tokens
        token_reported_calls += rep_calls
        total_role_calls += all_calls
        local_fast_repairs_saved += fast_saved

        combo_id, label, runtimes, roles_map = _combo_descriptor(task)
        bucket = combo_buckets.setdefault(combo_id, {
            'id': combo_id,
            'label': label,
            'runtimes': runtimes,
            'roles': roles_map,
            'tickets': 0,
            'completed': 0,
            'first_pass': 0,
            'elapsed': [],
            'repairs': [],
            'total_tokens': 0,
            'token_reported_calls': 0,
            'total_role_calls': 0,
            'local_fast_repairs_saved': 0,
        })
        bucket['tickets'] += 1
        if completed:
            bucket['completed'] += 1
        if first_pass:
            bucket['first_pass'] += 1
        if elapsed_val is not None:
            bucket['elapsed'].append(elapsed_val)
        bucket['repairs'].append(repairs)
        bucket['total_tokens'] += tokens
        bucket['token_reported_calls'] += rep_calls
        bucket['total_role_calls'] += all_calls
        bucket['local_fast_repairs_saved'] += fast_saved

        for entry in role_entries:
            rkey = (entry['role'], entry['runtime'], entry['model'])
            rb = role_buckets.setdefault(rkey, {
                'role': entry['role'],
                'role_label': ROLE_LABELS.get(entry['role'], entry['role']),
                'runtime': entry['runtime'],
                'model': entry['model'],
                'model_label': _short_model_name(entry['model']),
                'calls': 0,
                'completed_calls': 0,
                'durations': [],
                'total_tokens': 0,
                'token_reported_calls': 0,
            })
            rb['calls'] += 1
            if entry['completed']:
                rb['completed_calls'] += 1
            if entry['duration_ms'] is not None:
                rb['durations'].append(entry['duration_ms'])
            if entry['tokens'] is not None:
                rb['total_tokens'] += entry['tokens']
                rb['token_reported_calls'] += 1

    combos = []
    for bucket in sorted(combo_buckets.values(), key=lambda item: (-item['tickets'], item['label'])):
        combos.append({
            'id': bucket['id'],
            'label': bucket['label'],
            'runtimes': bucket['runtimes'],
            'roles': bucket['roles'],
            'tickets': bucket['tickets'],
            'completed': bucket['completed'],
            'first_pass_tickets': bucket['first_pass'],
            'first_pass_rate': round(bucket['first_pass'] / bucket['completed'], 4) if bucket['completed'] else None,
            'avg_elapsed_seconds': round(sum(bucket['elapsed']) / len(bucket['elapsed']), 1) if bucket['elapsed'] else None,
            'avg_repair_rounds': round(sum(bucket['repairs']) / len(bucket['repairs']), 2) if bucket['repairs'] else None,
            'total_tokens': bucket['total_tokens'],
            'token_reported_calls': bucket['token_reported_calls'],
            'total_role_calls': bucket['total_role_calls'],
            'local_fast_repairs_saved': bucket['local_fast_repairs_saved'],
        })

    roles_summary = []
    for rb in sorted(role_buckets.values(), key=lambda item: (-item['calls'], item['role'], item['model'])):
        roles_summary.append({
            'role': rb['role'],
            'role_label': rb['role_label'],
            'runtime': rb['runtime'],
            'model': rb['model'],
            'model_label': rb['model_label'],
            'calls': rb['calls'],
            'completed_calls': rb['completed_calls'],
            'avg_duration_ms': round(sum(rb['durations']) / len(rb['durations']), 1) if rb['durations'] else None,
            'total_tokens': rb['total_tokens'],
            'token_reported_calls': rb['token_reported_calls'],
        })

    return {
        'window_days': window,
        'generated_at': now(),
        'summary': {
            'total_tickets': total_tickets,
            'completed_tickets': completed_tickets,
            'first_pass_tickets': first_pass_tickets,
            'first_pass_rate': round(first_pass_tickets / completed_tickets, 4) if completed_tickets else None,
            'avg_elapsed_seconds': round(sum(elapsed_samples) / len(elapsed_samples), 1) if elapsed_samples else None,
            'avg_repair_rounds': round(sum(repair_samples) / len(repair_samples), 2) if repair_samples else None,
            'total_tokens': total_tokens,
            'token_reported_calls': token_reported_calls,
            'total_role_calls': total_role_calls,
            'local_fast_repairs_saved': local_fast_repairs_saved,
        },
        'combos': combos,
        'roles': roles_summary,
    }
