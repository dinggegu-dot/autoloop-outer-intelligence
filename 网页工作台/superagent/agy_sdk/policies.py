"""AGY SDK 伞形三级授权策略（L0 / L1 / L2）与预算熔断映射。

严格守住 Autoloop 确定性红线：
- L0（全自动免打扰）：只读侦察、隔离 worktree 内编辑与 OS 沙箱自测、单步快修；
- L1（乐观默认先行）：非破坏性假设写入与快照保留，允许继续推进并登记假设账本；
- L2（强制人工门禁）：破坏性命令、越权目录写入、外部网络/发消息/合并 main 必须经
  policy.ask_user 拦截并冻结该分支等待本人确认。
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Awaitable, Callable

DESTRUCTIVE_COMMAND_PATTERNS = (
    re.compile(r'(?:^|[;&|]\s*)rm\s+-(?:[a-zA-Z]*r[a-zA-Z]*f|[a-zA-Z]*f[a-zA-Z]*r)'),
    re.compile(r'\bgit\s+push\s+(?:--force|-f)\b'),
    re.compile(r'\bgit\s+reset\s+--hard\b'),
    re.compile(r'\bgit\s+merge\b.*\bmain\b'),
    re.compile(r'\bsudo\b'),
    re.compile(r'\bcurl\b.*(?:-X\s*(?:POST|PUT|DELETE|PATCH)|--data)'),
)

ROLE_BUDGETS: dict[str, dict[str, int]] = {
    'super_router': {'max_model_calls': 4, 'max_tool_calls': 12, 'max_output_tokens': 4000, 'max_total_tokens': 48000},
    'spec_contrast': {'max_model_calls': 2, 'max_tool_calls': 4, 'max_output_tokens': 1500, 'max_total_tokens': 24000},
    'capability_worker': {'max_model_calls': 18, 'max_tool_calls': 40, 'max_output_tokens': 16000, 'max_total_tokens': 160000},
    'shadow_verifier': {'max_model_calls': 6, 'max_tool_calls': 18, 'max_output_tokens': 5000, 'max_total_tokens': 64000},
    'steward': {'max_model_calls': 6, 'max_tool_calls': 16, 'max_output_tokens': 4000, 'max_total_tokens': 48000},
}


def is_destructive_command(command: str) -> bool:
    text = str(command or '').strip()
    return any(pattern.search(text) for pattern in DESTRUCTIVE_COMMAND_PATTERNS)


def path_within_roots(target_path: str, allowed_roots: list[str]) -> bool:
    if not target_path or not allowed_roots:
        return False
    try:
        resolved_target = Path(target_path).expanduser().resolve()
    except OSError:
        return False
    for root in allowed_roots:
        try:
            resolved_root = Path(root).expanduser().resolve()
            resolved_target.relative_to(resolved_root)
            return True
        except (OSError, ValueError):
            continue
    return False


def evaluate_mandate_action(
    *,
    role: str,
    tool_name: str,
    args: dict[str, Any] | None = None,
    mandate_tier: str = 'L0',
    write_roots: list[str] | None = None,
    read_roots: list[str] | None = None,
) -> dict[str, Any]:
    """确定性伞形策略评估器（供离线测试与非 SDK 路径复用同一安全边界）。"""
    payload = args or {}
    w_roots = list(write_roots or [])
    r_roots = list(read_roots or w_roots)

    if tool_name in ('view_file', 'list_directory', 'search_directory', 'find_file'):
        target = str(payload.get('AbsolutePath') or payload.get('Path') or payload.get('DirectoryPath') or '')
        if target and r_roots and not path_within_roots(target, r_roots):
            return {'decision': 'ask_user' if mandate_tier == 'L2' else 'deny', 'tier': 'L2',
                    'reason': f'路径超出本单授权只读范围: {target}'}
        return {'decision': 'allow', 'tier': 'L0', 'reason': '授权范围内只读检查'}

    if tool_name in ('create_file', 'edit_file'):
        if role in ('super_router', 'spec_contrast', 'shadow_verifier', 'steward'):
            return {'decision': 'deny', 'tier': 'L2', 'reason': f'只读角色 {role} 禁止写入文件'}
        target = str(payload.get('AbsolutePath') or payload.get('Path') or '')
        if not target or not path_within_roots(target, w_roots):
            return {'decision': 'deny', 'tier': 'L2', 'reason': f'写入路径不在本工作包独占写入域内: {target}'}
        return {'decision': 'allow', 'tier': 'L0', 'reason': '独占 worktree 内授权写入'}

    if tool_name == 'run_command':
        cmd = str(payload.get('CommandLine') or '')
        if is_destructive_command(cmd):
            return {'decision': 'ask_user', 'tier': 'L2', 'reason': '检测到高风险/不可逆命令，触发 L2 人工门禁'}
        if role in ('super_router', 'spec_contrast'):
            return {'decision': 'deny', 'tier': 'L2', 'reason': f'规划角色 {role} 禁止执行终端命令'}
        if role in ('capability_worker', 'shadow_verifier'):
            return {'decision': 'allow', 'tier': 'L0', 'reason': 'OS 级隔离沙箱受控验证'}
        return {'decision': 'ask_user', 'tier': 'L2', 'reason': '需确认后执行'}

    if tool_name in ('ask_question', 'finish', 'invoke_subagent'):
        return {'decision': 'allow', 'tier': 'L0', 'reason': '编排协调内置动作'}

    return {'decision': 'deny', 'tier': 'L2', 'reason': f'默认拒绝未授权工具: {tool_name}'}


def build_sdk_budget(role: str) -> Any:
    """构造 google.antigravity.types.BudgetConfig（精确按角色限流防失控）。"""
    from google.antigravity import types

    spec = ROLE_BUDGETS.get(role, ROLE_BUDGETS['capability_worker'])
    return types.BudgetConfig(
        max_model_calls=spec['max_model_calls'],
        max_tool_calls=spec['max_tool_calls'],
        max_output_tokens=spec['max_output_tokens'],
        max_total_tokens=spec['max_total_tokens'],
    )


def build_sdk_policies(
    *,
    role: str,
    workspaces: list[str],
    ask_user_handler: Callable[[Any], Awaitable[bool]] | None = None,
) -> list[Any]:
    """构造真实 google.antigravity.hooks.policy 安全策略链（默认拒绝 + 最小放行 + L2 门禁）。"""
    from google.antigravity.hooks import policy

    async def _default_deny_l2(_tool_call: Any) -> bool:
        return False

    handler = ask_user_handler or _default_deny_l2
    policies: list[Any] = [policy.deny_all()]
    if workspaces:
        policies.append(policy.workspace_only(workspaces))

    # 所有角色都允许在授权工作区内只读检索与完成输出
    for tool_name in ('view_file', 'list_directory', 'search_directory', 'find_file', 'finish'):
        policies.append(policy.allow(tool_name))

    if role == 'super_router':
        policies.append(policy.allow('ask_question'))
        policies.append(policy.allow('invoke_subagent'))
    elif role == 'capability_worker':
        policies.append(policy.allow('create_file'))
        policies.append(policy.allow('edit_file'))
        # 高风险/不可逆命令强制转 L2 人工门禁，其余在 OS 级沙箱内放行
        policies.append(
            policy.ask_user(
                'run_command',
                handler=handler,
                when=lambda args: is_destructive_command(args.get('CommandLine', '')),
                name='l2_destructive_command_gate',
            )
        )
        policies.append(policy.allow('run_command'))
    elif role == 'shadow_verifier':
        policies.append(policy.deny('create_file'))
        policies.append(policy.deny('edit_file'))
        policies.append(
            policy.deny(
                'run_command',
                when=lambda args: is_destructive_command(args.get('CommandLine', '')),
                name='shadow_verifier_deny_destructive',
            )
        )
        policies.append(policy.allow('run_command'))
    elif role in ('spec_contrast', 'steward'):
        policies.append(policy.deny('create_file'))
        policies.append(policy.deny('edit_file'))
        policies.append(policy.deny('run_command'))

    return policies
