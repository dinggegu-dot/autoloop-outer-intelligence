"""AGY SDK 默认拒绝策略与分角色预算。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .workspace_access import checked_path, safe_text_preview

ROLE_BUDGETS: dict[str, dict[str, int]] = {
    'super_router': {'max_model_calls': 4, 'max_tool_calls': 12, 'max_output_tokens': 4000, 'max_total_tokens': 48000},
    'spec_contrast': {'max_model_calls': 2, 'max_tool_calls': 4, 'max_output_tokens': 1500, 'max_total_tokens': 24000},
    'capability_worker': {'max_model_calls': 18, 'max_tool_calls': 40, 'max_output_tokens': 16000, 'max_total_tokens': 160000},
    'shadow_verifier': {'max_model_calls': 6, 'max_tool_calls': 18, 'max_output_tokens': 5000, 'max_total_tokens': 64000},
    'steward': {'max_model_calls': 6, 'max_tool_calls': 16, 'max_output_tokens': 4000, 'max_total_tokens': 48000},
}
_PATH_KEYS = (
    'path', 'file_path', 'directory_path', 'TargetFile', 'output_path', 'script_path',
    'ScriptPath', 'Path', 'AbsolutePath', 'DirectoryPath',
)
_READ_TOOL = 'read_workspace_file'


def path_within_roots(target_path: str, allowed_roots: list[str]) -> bool:
    target = checked_path(target_path, allow_missing=True)
    return target is not None and any(
        root is not None and target.is_relative_to(root)
        for root in (checked_path(item, allow_missing=True) for item in allowed_roots)
    )


def sdk_tool_names(role: str) -> tuple[str, ...]:
    if role == 'super_router':
        return ('finish', 'ask_question')
    if role in ROLE_BUDGETS:
        return ('finish',)
    raise ValueError('未知 SDK 角色')


def evaluate_mandate_action(
    *,
    role: str,
    tool_name: str,
    args: dict[str, Any] | None = None,
    mandate_tier: str = 'L0',
    read_roots: list[str] | None = None,
) -> dict[str, Any]:
    """SDK 和离线调用共用默认拒绝边界，确认状态不扩张工具权限。"""
    del mandate_tier
    payload = args or {}
    paths = [payload[key] for key in _PATH_KEYS if key in payload]
    target = paths[0] if len(paths) == 1 and isinstance(paths[0], str) else ''
    allowed = False
    if role in ROLE_BUDGETS:
        if tool_name == _READ_TOOL:
            allowed = role != 'spec_contrast' and path_within_roots(target, read_roots or [])
        else:
            allowed = tool_name in sdk_tool_names(role)
    if allowed:
        return {'decision': 'allow', 'tier': 'L0', 'reason': '角色及路径在授权范围内'}
    return {'decision': 'deny', 'tier': 'L2', 'reason': '工具或路径超出 SDK 角色授权'}


def build_workspace_reader(workspaces: list[str]) -> Callable[[str], str]:
    """使用宿主安全读取代替没有敏感内容过滤的 SDK 原生文件检索。"""
    read_roots = list(workspaces)

    def read_workspace_file(path: str) -> str:
        """Read up to 4000 characters from an authorized absolute workspace text path."""
        if path_within_roots(path, read_roots):
            text = safe_text_preview(Path(path), 4000)
            if text is not None:
                return text
        return '该文件不在授权范围内、不可读取或包含受保护的内容。'

    return read_workspace_file


def build_sdk_budget(role: str) -> Any:
    from google.antigravity import types

    return types.BudgetConfig(**ROLE_BUDGETS[role], scope=types.BudgetScope.LIFETIME)


def build_sdk_policies(
    *,
    role: str,
    workspaces: list[str],
    read_roots: list[str] | None = None,
) -> list[Any]:
    from google.antigravity.hooks import policy

    # 写入和命令由宿主处理，SDK 没有工作包级写入隔离与网络许可边界。
    r_roots = list(workspaces if read_roots is None else read_roots)
    policies = [policy.deny_all(), *policy.workspace_only(workspaces)]
    tool_names = sdk_tool_names(role)
    if role != 'spec_contrast' and r_roots:
        tool_names = (*tool_names, _READ_TOOL)
    for name in tool_names:
        def is_allowed(args: dict[str, Any], tool: str = name) -> bool:
            return evaluate_mandate_action(
                role=role, tool_name=tool, args=args, read_roots=r_roots,
            )['decision'] == 'allow'

        policies.append(policy.allow(name, when=is_allowed))
    return policies
