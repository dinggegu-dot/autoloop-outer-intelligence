"""四个正交 AGY SDK Agent 构建器 + 横向并行编排器（SuperAgentOrchestrator）+ 旁路管家分析器。

四个 Agent 职责：
1. Super-Router（外层自治路由、确认漏斗与无冲突横向拆包）
2. Capability Worker（1..N 横向真并行，独占 worktree 一次性落盘 + OS 沙箱自测）
3. Shadow Verifier（与执行者同一秒并行启动预热用例，落盘后 0 等待实物取证验收）
4. Steward（100% 异步旁路：PR 审计意见分类、退回批注沉淀候选规则、30 天路由建议）
"""
from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field
import hashlib
import time
from typing import Any, Awaitable, Callable

from .confirmation_funnel import build_decision_board
from .spec_contrast import validate_timeout_seconds
from .hooks_bridge import SuperAgentHooksBridge
from .policies import build_sdk_budget, build_sdk_policies, build_workspace_reader, sdk_tool_names
from .workspace_access import checked_path
from .schemas import (
    ShadowVerifyReport,
    StewardInsight,
    SuperAgentPlan,
    WorkPackageDAG,
    WorkPackageNode,
    get_pydantic_schemas,
    normalize_work_path,
)

WorkerCallable = Callable[[WorkPackageNode, SuperAgentHooksBridge], Awaitable[dict[str, Any]]]
VerifierPrewarmCallable = Callable[[WorkPackageDAG, SuperAgentHooksBridge], Awaitable[list[str]]]
VerifierRunCallable = Callable[[WorkPackageDAG, dict[str, dict[str, Any]], list[str], SuperAgentHooksBridge], Awaitable[ShadowVerifyReport]]


class BranchL2PauseRequired(Exception):
    """单个并行分支执行途中命中 L2 高风险分叉：仅冻结该分支，不阻塞其余并行分支。"""

    def __init__(self, package_id: str, prompt: str, options: list[dict[str, Any]] | None = None) -> None:
        super().__init__(prompt)
        self.package_id = package_id
        self.prompt = prompt
        self.options = list(options or [])


def build_super_router_config(
    *,
    workspaces: list[str],
    hooks_bridge: SuperAgentHooksBridge | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> Any:
    """构造真实的 AGY SDK Super-Router（支持交互确认，由宿主按工作包派发 Agent）。"""
    from google.antigravity import LocalAgentConfig, types

    schemas = get_pydantic_schemas()
    kwargs: dict[str, Any] = {
        'system_instructions': (
            '你是 Autoloop Super-Router（自治路由与确认架构师）。'
            '先只读自查背景事实，再按可逆性分三桶；单轮最多向用户提出 4 个承重墙级确认题，'
            '优先横向拆分写入路径完全不重叠的并行工作包。'
        ),
        'workspaces': list(workspaces),
        'tools': [build_workspace_reader(workspaces)] if workspaces else [],
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            enabled_tools=[types.BuiltinTools(name) for name in sdk_tool_names('super_router')],
            agent_behavior=types.AgentBehavior.INTERACTIVE,
        ),
        'policies': build_sdk_policies(role='super_router', workspaces=workspaces),
        'budget_config': build_sdk_budget('super_router'),
        'response_schema': schemas.get('DecisionBoardModel'),
    }
    if hooks_bridge is not None:
        kwargs['hooks'] = hooks_bridge.build_sdk_hooks(package_id='router', agent_id='super_router')
    if model:
        kwargs['model'] = model
    if api_key:
        kwargs['api_key'] = api_key
    return LocalAgentConfig(**kwargs)


def build_capability_worker_config(
    *,
    package: WorkPackageNode,
    worktree_dir: str,
    hooks_bridge: SuperAgentHooksBridge | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> Any:
    """构造读取仅限工作包授权路径的 AGY SDK Capability Worker。"""
    from google.antigravity import LocalAgentConfig, types

    workspace = checked_path(worktree_dir)
    if workspace is None or not workspace.is_dir():
        raise ValueError('执行者需要有效的独立工作区')
    def package_scopes(paths: list[str]) -> list[str]:
        if not isinstance(paths, list):
            raise ValueError('工作包路径清单必须为列表')
        roots = []
        for item in paths:
            target = checked_path(workspace / normalize_work_path(item), allow_missing=True)
            if target is None or target == workspace or not target.is_relative_to(workspace):
                raise ValueError('工作包路径超出独立工作区或包含受保护的路径')
            roots.append(str(target))
        return roots

    write_roots = package_scopes(package.write_paths)
    if not write_roots:
        raise ValueError('执行者需要独占写入域')
    read_roots = [*write_roots, *package_scopes(package.read_paths)]
    workspaces = [str(workspace)]

    kwargs: dict[str, Any] = {
        'system_instructions': (
            f'你是 Autoloop 并行执行者，负责工作包 {package.package_id}（{package.title}）。'
            f'宿主审查并落盘的独占路径前缀仅限：{", ".join(package.write_paths)}。'
            '请提交完整实现，由宿主落盘并运行验收。'
        ),
        'workspaces': workspaces,
        'tools': [build_workspace_reader(read_roots)],
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            enabled_tools=[types.BuiltinTools(name) for name in sdk_tool_names('capability_worker')],
        ),
        'policies': build_sdk_policies(
            role='capability_worker',
            workspaces=workspaces,
            read_roots=read_roots,
        ),
        'budget_config': build_sdk_budget('capability_worker'),
    }
    if hooks_bridge is not None:
        kwargs['hooks'] = hooks_bridge.build_sdk_hooks(
            package_id=package.package_id,
            agent_id='capability_worker',
            require_evidence_summary=True,
        )
    if model or package.model_hint:
        kwargs['model'] = model or package.model_hint
    if api_key:
        kwargs['api_key'] = api_key
    return LocalAgentConfig(**kwargs)


def build_shadow_verifier_config(
    *,
    workspaces: list[str],
    hooks_bridge: SuperAgentHooksBridge | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> Any:
    """构造只读影子取证验收 Agent（与执行者并行预热检查脚本与视觉/Diff 清单）。"""
    from google.antigravity import LocalAgentConfig, types

    schemas = get_pydantic_schemas()
    kwargs: dict[str, Any] = {
        'system_instructions': (
            '你是 Autoloop 独立影子取证验收者（只读）。'
            '先依据用户原话和假设账本准备边界检查项；执行者交稿后立即开展客观与视觉/Diff 取证，'
            '精准指出阻断缺陷所属的工作包，绝不修改业务源码。'
        ),
        'workspaces': list(workspaces),
        'tools': [build_workspace_reader(workspaces)] if workspaces else [],
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            enabled_tools=[types.BuiltinTools(name) for name in sdk_tool_names('shadow_verifier')],
        ),
        'policies': build_sdk_policies(role='shadow_verifier', workspaces=workspaces),
        'budget_config': build_sdk_budget('shadow_verifier'),
        'response_schema': schemas.get('ShadowVerifyModel'),
    }
    if hooks_bridge is not None:
        kwargs['hooks'] = hooks_bridge.build_sdk_hooks(
            package_id='shadow-verifier',
            agent_id='shadow_verifier',
            require_evidence_summary=True,
        )
    if model:
        kwargs['model'] = model
    if api_key:
        kwargs['api_key'] = api_key
    return LocalAgentConfig(**kwargs)


def build_steward_config(
    *,
    workspaces: list[str],
    hooks_bridge: SuperAgentHooksBridge | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> Any:
    """构造 100% 旁路异步管家 Agent（不阻塞任务主链路）。"""
    from google.antigravity import LocalAgentConfig, types

    schemas = get_pydantic_schemas()
    kwargs: dict[str, Any] = {
        'system_instructions': (
            '你是 Autoloop 异步自愈与复盘管家（只读分析）。'
            '识别 PR 审计意见中的明确 Bug 与产品取舍，并从高频退回批注中提炼候选默认规则与模型路由建议。'
        ),
        'workspaces': list(workspaces),
        'tools': [build_workspace_reader(workspaces)] if workspaces else [],
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            enabled_tools=[types.BuiltinTools(name) for name in sdk_tool_names('steward')],
        ),
        'policies': build_sdk_policies(role='steward', workspaces=workspaces),
        'budget_config': build_sdk_budget('steward'),
        'response_schema': schemas.get('StewardInsightListModel'),
    }
    if hooks_bridge is not None:
        kwargs['hooks'] = hooks_bridge.build_sdk_hooks(package_id='steward', agent_id='steward')
    if model:
        kwargs['model'] = model
    if api_key:
        kwargs['api_key'] = api_key
    return LocalAgentConfig(**kwargs)


def synthesize_horizontal_dag(
    *,
    ticket_id: str,
    goal_text: str,
    contrast_mode: str = 'skip',
) -> WorkPackageDAG:
    """按互不重叠的写入域拆分并行工作包。"""
    low = str(goal_text or '').lower()
    has_backend = any(k in low for k in ('后端', '接口', 'api', '数据库', 'sqlite', 'agent', 'sdk', 'router', '引擎', '编排'))
    has_frontend = any(k in low for k in ('前端', '页面', '界面', 'ui', '按钮', '看板', '弹窗', '卡片'))
    has_feishu = any(k in low for k in ('飞书', 'feishu', '双端', '早报'))
    has_docs = any(k in low for k in ('readme', '架构图', 'svg', '文档', 'github'))

    packages: list[WorkPackageNode] = []
    if has_backend:
        packages.append(WorkPackageNode(
            package_id='pkg-backend',
            title='后端与编排核心模块',
            capability='backend',
            write_paths=['网页工作台/superagent', '网页工作台/server.py', '网页工作台/workbench.py'],
            acceptance_focus=['单元与接口回归通过', '权限与预算边界受控'],
        ))
    if has_frontend:
        packages.append(WorkPackageNode(
            package_id='pkg-frontend',
            title='统一单壳前端组件模块',
            capability='frontend',
            write_paths=['网页工作台/frontend'],
            acceptance_focus=['node --check 与前端模块单测通过', '交互状态无竞态'],
        ))
    if has_feishu:
        packages.append(WorkPackageNode(
            package_id='pkg-feishu',
            title='飞书双端卡片与投影模块',
            capability='backend',
            write_paths=['飞书工作入口', '网页工作台/outer_channels.py'],
            acceptance_focus=['飞书卡片渲染与点选回调测试通过'],
        ))
    if has_docs and len(packages) < 4:
        packages.append(WorkPackageNode(
            package_id='pkg-docs',
            title='架构图与 README 表面展示更新',
            capability='docs',
            write_paths=['docs/assets', 'README.md', 'docs/showcase-verification.md'],
            acceptance_focus=['全部 SVG 通过 XML 与全幅目视检验', '全部图片直接内嵌 README 表面'],
        ))

    if not packages:
        packages.append(WorkPackageNode(
            package_id='pkg-primary',
            title='单一交付主工作包',
            capability='general',
            write_paths=['output'],
            acceptance_focus=['满足本单批准目标与影子取证核验'],
        ))

    rationale = (
        f'横向拆为 {len(packages)} 个写入域严格隔离的并行工作包，同时并跑影子取证验收，串行深度压缩为 2 步。'
    )
    dag_id = 'dag-' + hashlib.sha256(f'{ticket_id}:{len(packages)}:{goal_text}'.encode('utf-8')).hexdigest()[:10]
    return WorkPackageDAG(
        dag_id=dag_id,
        contrast_mode=contrast_mode,
        packages=packages,
        shadow_verifier_enabled=True,
        estimated_serial_depth=2,
        routing_rationale=rationale,
    )


@dataclass
class OrchestrationRunResult:
    ticket_id: str
    status: str  # completed | partial_awaiting_l2 | needs_fast_repair
    package_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    paused_branches: dict[str, dict[str, Any]] = field(default_factory=dict)
    shadow_report: ShadowVerifyReport | None = None
    wall_clock_ms: int = 0
    serial_equivalent_ms: int = 0
    speedup_ratio: float = 1.0
    serial_depth: int = 2
    telemetry: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            'ticket_id': self.ticket_id,
            'status': self.status,
            'package_results': self.package_results,
            'paused_branches': self.paused_branches,
            'shadow_report': self.shadow_report.to_dict() if self.shadow_report else None,
            'wall_clock_ms': self.wall_clock_ms,
            'serial_equivalent_ms': self.serial_equivalent_ms,
            'speedup_ratio': round(self.speedup_ratio, 2),
            'serial_depth': self.serial_depth,
            'telemetry': self.telemetry,
        }


class SuperAgentOrchestrator:
    """横向并行 DAG 编排器：支持主执行包真并行 + 影子取证并跑 + 单分支非阻塞 L2 暂停。"""

    def __init__(self, *, emit_event: Callable[[dict[str, Any]], None] | None = None) -> None:
        self._emit_event = emit_event

    async def plan_ticket(
        self,
        *,
        ticket_id: str,
        ticket_revision: int,
        goal_text: str,
        acceptance_text: str = '',
        repo_root: str | None = None,
        local_references: list[dict[str, Any]] | None = None,
        recent_tickets: list[dict[str, Any]] | None = None,
        team_stats: dict[str, Any] | None = None,
        explicit_unknowns: list[dict[str, Any]] | None = None,
        contrast_runner: Any = None,
        use_live_sdk: bool = False,
        backend: str = 'deterministic',
        cli_backend: Any = None,
        contrast_timeout: float | None = None,
        allow_model_input: bool = False,
        blind_mode: bool = False,
        round_index: int = 1,
    ) -> SuperAgentPlan:
        board = await build_decision_board(
            ticket_id=ticket_id,
            ticket_revision=ticket_revision,
            goal_text=goal_text,
            acceptance_text=acceptance_text,
            repo_root=repo_root,
            local_references=local_references,
            recent_tickets=recent_tickets,
            team_stats=team_stats,
            explicit_unknowns=explicit_unknowns,
            contrast_runner=contrast_runner,
            use_live_sdk=use_live_sdk,
            backend=backend,
            cli_backend=cli_backend,
            contrast_timeout=contrast_timeout,
            allow_model_input=allow_model_input,
            blind_mode=blind_mode,
            round_index=round_index,
        )
        if blind_mode:
            contrast_mode = 'blind_parallel'
        elif board.contrast_slices:
            contrast_mode = 'spec_slice_parallel'
        else:
            contrast_mode = 'skip'
        dag = synthesize_horizontal_dag(
            ticket_id=ticket_id,
            goal_text=goal_text,
            contrast_mode=contrast_mode,
        )
        mandate_tier = 'L2' if (board.requires_human_confirmation or board.deferred_question_count) else ('L1' if board.assumption_log else 'L0')
        return SuperAgentPlan(
            ticket_id=ticket_id,
            mandate_tier=mandate_tier,
            decision_board=board,
            dag=dag,
            selected_models_note='工作包由宿主分派。模型按已批准的执行配置选择。',
        )

    async def execute_with_agy_cli(
        self,
        *,
        ticket_id: str,
        goal_text: str,
        dag: WorkPackageDAG,
        allow_model_input: bool = False,
        confirmed_text: str = '',
        cli_backend: Any = None,
        worker_timeout: float = 120.0,
        verifier_run_fn: VerifierRunCallable | None = None,
    ) -> OrchestrationRunResult:
        """并行生成工作包方案，由宿主取证回调验收实际交付。"""
        if allow_model_input is not True:
            raise ValueError('Antigravity CLI 并行执行需要本次模型输入授权')
        if dag.shadow_verifier_enabled is not True:
            raise ValueError('Antigravity CLI 并行执行必须启用影子取证')
        worker_timeout = validate_timeout_seconds(worker_timeout, maximum=300.0)
        verify_timeout = min(90.0, worker_timeout)

        from .cli_backend import AgyCliBackend

        cli = cli_backend if cli_backend is not None else AgyCliBackend()

        async def _worker(pkg: WorkPackageNode, bridge: SuperAgentHooksBridge) -> dict[str, Any]:
            res = await asyncio.wait_for(cli.run_worker_package(
                pkg,
                bridge,
                goal_text=goal_text,
                allow_model_input=True,
                confirmed_text=confirmed_text,
                timeout_seconds=worker_timeout,
            ), timeout=worker_timeout)
            blocker = res['l2_blocker'].strip()
            if blocker:
                raise BranchL2PauseRequired(pkg.package_id, blocker, [{'id': 'approve', 'label': '确认放行'}])
            pkg.validate_reported_files(res['artifacts_planned'])
            return res

        async def _prewarm(d: WorkPackageDAG, bridge: SuperAgentHooksBridge) -> list[str]:
            return await asyncio.wait_for(cli.run_shadow_prewarm(
                d, bridge, goal_text=goal_text, allow_model_input=True, timeout_seconds=verify_timeout,
            ), timeout=verify_timeout)

        async def _verify(
            d: WorkPackageDAG,
            results: dict[str, dict[str, Any]],
            checks: list[str],
            bridge: SuperAgentHooksBridge,
        ) -> ShadowVerifyReport:
            if len(results) != len(d.packages):
                return ShadowVerifyReport(
                    passed=False,
                    prewarm_checks_ready=checks,
                    evidence_summary='部分工作包未完成，暂不能签发整体验收。',
                )
            report = await asyncio.wait_for(cli.run_shadow_verify(
                d, results, checks, bridge,
                goal_text=goal_text, allow_model_input=True, timeout_seconds=verify_timeout,
            ), timeout=verify_timeout)
            if verifier_run_fn is None:
                report.passed = False
                report.evidence_summary = '缺少宿主对实际交付的独立验收证据，暂不能签发。'
                return report
            host_report = await asyncio.wait_for(verifier_run_fn(d, results, checks, bridge), timeout=verify_timeout)
            if report.passed is not True or report.blocking_defects:
                report.passed = False
                return report
            return host_report

        return await self.execute_dag(
            ticket_id=ticket_id,
            dag=dag,
            worker_fn=_worker,
            verifier_prewarm_fn=_prewarm,
            verifier_run_fn=_verify,
        )

    async def execute_with_drivers(
        self,
        *,
        ticket_id: str,
        dag: WorkPackageDAG,
        workspace_root: str,
        profile: dict[str, Any],
        goal_text: str = '',
        allow_model_input: bool = False,
        verifier_run_fn: VerifierRunCallable | None = None,
        worker_timeout: float = 240.0,
        verify_timeout: float = 120.0,
    ) -> OrchestrationRunResult:
        """双 CLI 平权并行编排：每个工作包在独立 worktree/隔离目录中走冻结的 Codex 或 AGY 驱动执行并校验独占写域。"""
        if allow_model_input is not True:
            raise ValueError('双 CLI 并行编排需要本次模型输入授权')
        worker_timeout = validate_timeout_seconds(worker_timeout, maximum=300.0)
        verify_timeout = validate_timeout_seconds(verify_timeout, maximum=300.0)
        dag.validate_dag()

        from pathlib import Path
        import tempfile
        import hashlib
        import re
        import shutil
        import threading
        from superagent.drivers.base import DriverRequest, MODE_WORKSPACE_RO, MODE_WORKSPACE_RW
        from superagent.drivers.registry import get_driver
        from superagent.team_profiles import role_effort, role_runtime, supported
        from superagent.worktree_manager import (
            _normalize_prefix,
            _within_prefixes,
            create_isolated_worktree,
            git_changeset_manifest,
            git_head_sha,
            is_git_repo,
            remove_isolated_worktree,
        )
        from .cli_backend import SHADOW_VERIFY_JSON_SCHEMA, WORKER_OUTPUT_JSON_SCHEMA

        if not supported(profile):
            raise ValueError('无效或不兼容的小队执行配置')
        dag.validate_dag()
        for pkg in dag.packages:
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', str(pkg.package_id or '')):
                raise ValueError(f'工作包编号含不安全字符：{pkg.package_id}')

        root = Path(workspace_root).resolve(strict=True)
        use_git = is_git_repo(root)
        base_sha = git_head_sha(root) if use_git else None
        impl_rt = role_runtime(profile, 'implementer')
        impl_model = profile['roles']['implementer']
        impl_effort = role_effort(profile, 'implementer', 'medium')
        rev_rt = role_runtime(profile, 'reviewer')
        rev_model = profile['roles']['reviewer']
        rev_effort = role_effort(profile, 'reviewer', 'high')

        def _snapshot_tree(tree_root: Path) -> dict[str, str]:
            snap: dict[str, str] = {}
            for item in sorted(tree_root.rglob('*')):
                rel = item.relative_to(tree_root)
                if '.git' in rel.parts or '__pycache__' in rel.parts or item.is_symlink():
                    continue
                if item.is_file():
                    snap[rel.as_posix()] = hashlib.sha256(item.read_bytes()).hexdigest()
            return snap

        stage_lock = threading.Lock()
        staged_tmp = Path(tempfile.mkdtemp(prefix='autoloop-dag-stage-', dir='/private/tmp')).resolve()
        staged_ws = staged_tmp / 'verify-ws'
        if use_git:
            create_isolated_worktree(root, staged_ws, ref=base_sha)
        else:
            shutil.copytree(root, staged_ws, symlinks=False, ignore=shutil.ignore_patterns('.git', '__pycache__'))

        def _apply_to_stage(src_ws: Path, files_map: dict[str, str], deleted_paths: list[str]) -> None:
            with stage_lock:
                for rel in deleted_paths:
                    target = (staged_ws / rel).resolve()
                    target.relative_to(staged_ws)
                    if target.exists():
                        target.unlink()
                for rel in sorted(files_map):
                    src = (src_ws / rel).resolve(strict=True)
                    src.relative_to(src_ws)
                    dst = (staged_ws / rel)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.resolve().relative_to(staged_ws) if dst.exists() else dst.parent.resolve().relative_to(staged_ws)
                    shutil.copyfile(src, dst)

        async def _worker(pkg: WorkPackageNode, bridge: SuperAgentHooksBridge) -> dict[str, Any]:
            bridge.record(pkg.package_id, 'capability_worker', 'driver_start', f'通过 {impl_rt}/{impl_model} 启动工作包')

            def _run_pkg() -> dict[str, Any]:
                with tempfile.TemporaryDirectory(prefix=f'autoloop-wp-{pkg.package_id}-', dir='/private/tmp') as tmp:
                    tmp_path = Path(tmp).resolve()
                    out_dir = tmp_path / 'out'
                    out_dir.mkdir()
                    if use_git:
                        pkg_ws = create_isolated_worktree(root, tmp_path / 'wt', ref=base_sha)
                        before_snap = None
                    else:
                        pkg_ws = tmp_path / 'ws'
                        shutil.copytree(root, pkg_ws, symlinks=False, ignore=shutil.ignore_patterns('.git', '__pycache__'))
                        before_snap = _snapshot_tree(pkg_ws)
                    try:
                        prompt = (
                            f'你是并行执行 Agent，负责工作包 {pkg.package_id}（{pkg.title}）。\n'
                            f'总目标：{goal_text}\n'
                            f'授权独占写域前缀（严禁修改此范围外文件）：{", ".join(pkg.write_paths)}\n'
                            f'验收重点：{", ".join(getattr(pkg, "acceptance_focus", ()) or ())}\n'
                            '直接在当前工作区完成修改并运行沙箱测试，最后按 JSON Schema 返回结果。'
                        )
                        req = DriverRequest(
                            role='implementer',
                            mode=MODE_WORKSPACE_RW,
                            model=impl_model,
                            effort=impl_effort,
                            prompt=prompt,
                            schema=WORKER_OUTPUT_JSON_SCHEMA,
                            workspace=pkg_ws,
                            output_dir=out_dir,
                            deadline=time.monotonic() + worker_timeout,
                        )
                        receipt = get_driver(impl_rt).invoke(req)
                        result = dict(receipt['result'])
                        result['driver'] = impl_rt
                        result['model'] = receipt.get('model', impl_model)
                        result['usage'] = receipt.get('usage')
                        if use_git:
                            changes = git_changeset_manifest(
                                pkg_ws, base_sha=base_sha, allowed_write_prefixes=pkg.write_paths,
                            )
                            _apply_to_stage(pkg_ws, changes['files'], changes['deleted'])
                            result['changeset_manifest'] = changes
                            result['artifacts_written'] = changes['artifacts']
                        else:
                            assert before_snap is not None
                            after_snap = _snapshot_tree(pkg_ws)
                            prefixes = tuple(_normalize_prefix(p) for p in pkg.write_paths)
                            written = {
                                rel: sha for rel, sha in after_snap.items()
                                if before_snap.get(rel) != sha
                            }
                            deleted = [rel for rel in before_snap if rel not in after_snap]
                            for rel in (*written.keys(), *deleted):
                                if not _within_prefixes(rel, prefixes):
                                    raise ValueError(f'变更文件越出工作包授权写域：{rel}')
                            _apply_to_stage(pkg_ws, written, deleted)
                            result['artifacts_written'] = sorted(written.keys())
                            result['changeset_manifest'] = {
                                'mode': 'isolated_copy',
                                'artifacts': sorted(written.keys()),
                                'files': written,
                                'deleted': sorted(deleted),
                            }
                        return result
                    finally:
                        if use_git:
                            remove_isolated_worktree(root, pkg_ws)

            res = await asyncio.wait_for(asyncio.to_thread(_run_pkg), timeout=worker_timeout)
            blocker = str(res.get('l2_blocker') or '').strip()
            if blocker:
                raise BranchL2PauseRequired(pkg.package_id, blocker, [{'id': 'approve', 'label': '确认放行'}])
            pkg.validate_reported_files(res.get('artifacts_planned') or [])
            return res

        async def _verify(
            d: WorkPackageDAG,
            results: dict[str, dict[str, Any]],
            checks: list[str],
            bridge: SuperAgentHooksBridge,
        ) -> ShadowVerifyReport:
            if len(results) != len(d.packages):
                return ShadowVerifyReport(passed=False, prewarm_checks_ready=checks, evidence_summary='部分工作包未完成，暂不能签发。')

            def _run_review() -> dict[str, Any]:
                with tempfile.TemporaryDirectory(prefix='autoloop-shadow-verify-', dir='/private/tmp') as tmp:
                    out_dir = Path(tmp).resolve()
                    prompt = (
                        f'你是只读独立复核 Agent（{rev_rt}/{rev_model}）。\n'
                        f'总目标：{goal_text}\n'
                        f'工作包回执摘要：{results}\n'
                        '请只读核对工作区并按 JSON Schema 给出结构化验收报告。'
                    )
                    req = DriverRequest(
                        role='reviewer',
                        mode=MODE_WORKSPACE_RO,
                        model=rev_model,
                        effort=rev_effort,
                        prompt=prompt,
                        schema=SHADOW_VERIFY_JSON_SCHEMA,
                        workspace=staged_ws,
                        output_dir=out_dir,
                        deadline=time.monotonic() + verify_timeout,
                    )
                    return get_driver(rev_rt).invoke(req)['result']

            reviewed = await asyncio.wait_for(asyncio.to_thread(_run_review), timeout=verify_timeout)
            report = ShadowVerifyReport(
                passed=bool(reviewed.get('passed')),
                prewarm_checks_ready=checks,
                evidence_summary=str(reviewed.get('evidence_summary') or ''),
                blocking_defects=list(reviewed.get('blocking_defects') or []),
                assumption_warnings=list(reviewed.get('assumption_warnings') or []),
            )
            if verifier_run_fn is None:
                report.passed = False
                report.evidence_summary = '缺少宿主独立验收证据，暂不能签发。'
                return report
            host_report = await asyncio.wait_for(verifier_run_fn(d, results, checks, bridge), timeout=verify_timeout)
            if report.passed is not True or report.blocking_defects:
                report.passed = False
                return report
            return host_report

        try:
            return await self.execute_dag(
                ticket_id=ticket_id,
                dag=dag,
                worker_fn=_worker,
                verifier_run_fn=_verify,
            )
        finally:
            if use_git:
                remove_isolated_worktree(root, staged_ws)
            shutil.rmtree(staged_tmp, ignore_errors=True)

    async def execute_dag(
        self,
        *,
        ticket_id: str,
        dag: WorkPackageDAG,
        worker_fn: WorkerCallable,
        verifier_prewarm_fn: VerifierPrewarmCallable | None = None,
        verifier_run_fn: VerifierRunCallable | None = None,
    ) -> OrchestrationRunResult:
        """按拓扑波次横向并行跑完无冲突工作包，并与影子取证 Agent 同步预热。"""
        dag.validate_dag()
        bridge = SuperAgentHooksBridge(ticket_id=ticket_id, emit_event=self._emit_event)
        wall_start = time.monotonic()
        serial_accum_ms = 0

        async def _default_prewarm(_d: WorkPackageDAG, b: SuperAgentHooksBridge) -> list[str]:
            b.record('shadow-verifier', 'shadow_verifier', 'prewarm', '等待宿主提供独立验收证据')
            return []

        async def _prewarm() -> tuple[list[str], int]:
            t0 = time.monotonic()
            branch = bridge.branch('shadow-verifier', 'shadow_verifier')
            branch.status = 'running'
            branch.started_monotonic = t0
            checks = await (verifier_prewarm_fn or _default_prewarm)(dag, bridge)
            return checks, max(1, int((time.monotonic() - t0) * 1000))

        prewarm_task = asyncio.create_task(_prewarm()) if dag.shadow_verifier_enabled else None
        remaining = {pkg.package_id: pkg for pkg in dag.packages}
        running: dict[asyncio.Task, str] = {}
        package_results: dict[str, dict[str, Any]] = {}
        paused_branches: dict[str, dict[str, Any]] = {}
        failed_branches: set[str] = set()
        depths: dict[str, int] = {}

        async def _run_one(pkg: WorkPackageNode) -> tuple[str, dict[str, Any], int]:
            t0 = time.monotonic()
            b = bridge.branch(pkg.package_id, 'capability_worker')
            b.status = 'running'
            b.started_monotonic = t0
            bridge.record(pkg.package_id, 'capability_worker', 'start', f'并行开工：{pkg.title}')
            try:
                result = await worker_fn(pkg, bridge)
                if b.status == 'failed':
                    b.finished_monotonic = b.finished_monotonic or time.monotonic()
                    dur = max(1, int((b.finished_monotonic - t0) * 1000))
                    bridge.record(pkg.package_id, 'capability_worker', 'worker_failed', '分支未完成，依赖任务暂停')
                    return 'failed', {}, dur
                if b.status == 'awaiting_l2':
                    pending = b.pending_l2_prompt or {}
                    raise BranchL2PauseRequired(
                        pkg.package_id, pending.get('prompt', '此分支等待人工确认'), pending.get('options'),
                    )
                if not isinstance(result, dict):
                    raise ValueError('工作包执行结果必须为对象')
                if 'files' in result:
                    pkg.validate_reported_files(result['files'])
            except BranchL2PauseRequired as pause:
                if pause.package_id != pkg.package_id:
                    raise ValueError('待确认分支与当前执行工作包不一致') from None
                b.finished_monotonic = b.finished_monotonic or time.monotonic()
                dur = max(1, int((b.finished_monotonic - t0) * 1000))
                b.status = 'awaiting_l2'
                b.pending_l2_prompt = {'prompt': pause.prompt, 'options': pause.options}
                bridge.record(pkg.package_id, 'capability_worker', 'branch_l2_pause',
                              f'分支 {pkg.package_id} 等待 L2 拍板，其他并行分支照常推进')
                return 'paused', dict(b.pending_l2_prompt, elapsed_ms=dur), dur
            b.finished_monotonic = time.monotonic()
            dur = max(1, int((b.finished_monotonic - t0) * 1000))
            b.status = 'completed'
            bridge.record(pkg.package_id, 'capability_worker', 'done', f'工作包已提交执行结果：{pkg.title}')
            return 'completed', dict(result, elapsed_ms=dur), dur

        shadow_report: ShadowVerifyReport | None = None
        try:
            while remaining or running:
                ready = [pkg for pkg in remaining.values() if set(pkg.depends_on) <= package_results.keys()]
                for pkg in ready:
                    remaining.pop(pkg.package_id)
                    depths[pkg.package_id] = 1 + max((depths[dep] for dep in pkg.depends_on), default=0)
                    running[asyncio.create_task(_run_one(pkg))] = pkg.package_id
                if not running:
                    break
                done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    state, payload, duration = task.result()
                    pid = running.pop(task)
                    serial_accum_ms += duration
                    if state == 'completed':
                        package_results[pid] = payload
                    elif state == 'paused':
                        paused_branches[pid] = payload
                    else:
                        failed_branches.add(pid)
            if prewarm_task is not None:
                prewarm_checks, prewarm_ms = await prewarm_task
        except BaseException:
            tasks = list(running)
            if prewarm_task is not None:
                tasks.append(prewarm_task)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

        if prewarm_task is not None:
            serial_accum_ms += prewarm_ms
            v0 = time.monotonic()
            branch = bridge.branch('shadow-verifier', 'shadow_verifier')
            if verifier_run_fn is not None:
                shadow_report = await verifier_run_fn(dag, package_results, prewarm_checks, bridge)
                if (not isinstance(shadow_report, ShadowVerifyReport)
                        or type(shadow_report.passed) is not bool
                        or not isinstance(shadow_report.evidence_summary, str)):
                    raise ValueError('影子验收结果必须为取证报告')
            else:
                shadow_report = ShadowVerifyReport(
                    passed=False,
                    prewarm_checks_ready=prewarm_checks,
                    evidence_summary='缺少独立验收结果，交付尚未通过核验。',
                )
            if failed_branches or paused_branches:
                shadow_report.passed = False
                shadow_report.evidence_summary = '部分工作包未完成，暂不能签发整体验收。'
            elif (branch.status == 'failed' or not shadow_report.evidence_summary.strip()
                  or shadow_report.blocking_defects):
                shadow_report.passed = False
                if not shadow_report.evidence_summary.strip() or branch.status == 'failed':
                    shadow_report.evidence_summary = '缺少独立验收结果，交付尚未通过核验。'
            verify_ms = max(1, int((time.monotonic() - v0) * 1000))
            shadow_report.prewarm_ms = shadow_report.prewarm_ms or prewarm_ms
            shadow_report.verify_ms = verify_ms
            serial_accum_ms += verify_ms
            branch.finished_monotonic = branch.finished_monotonic or time.monotonic()
            if branch.status != 'failed':
                branch.status = 'completed' if shadow_report.passed else 'failed'
            bridge.record('shadow-verifier', 'shadow_verifier', 'verify_done', shadow_report.evidence_summary)

        wall_ms = max(1, int((time.monotonic() - wall_start) * 1000))
        speedup = serial_accum_ms / float(wall_ms) if wall_ms > 0 else 1.0
        if failed_branches:
            final_status = 'needs_fast_repair'
        elif paused_branches:
            final_status = 'partial_awaiting_l2'
        elif shadow_report and not shadow_report.passed:
            final_status = 'needs_fast_repair'
        else:
            final_status = 'completed'

        return OrchestrationRunResult(
            ticket_id=ticket_id,
            status=final_status,
            package_results=package_results,
            paused_branches=paused_branches,
            shadow_report=shadow_report,
            wall_clock_ms=wall_ms,
            serial_equivalent_ms=serial_accum_ms,
            speedup_ratio=speedup,
            serial_depth=max(depths.values(), default=0) + (1 if dag.shadow_verifier_enabled else 0),
            telemetry=bridge.live_summary(),
        )

    async def run_parallel_blind_contrast(
        self,
        *,
        ticket_id: str,
        candidate_a_fn: Callable[[], Awaitable[dict[str, Any]]],
        candidate_b_fn: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """在受信侧并行运行两路候选回调，结果仅交给盲评封存流程。"""
        t0 = time.monotonic()

        async def _timed(fn: Callable[[], Awaitable[dict[str, Any]]]) -> tuple[dict[str, Any], int]:
            s = time.monotonic()
            out = await fn()
            return out, max(1, int((time.monotonic() - s) * 1000))

        (res_a, ms_a), (res_b, ms_b) = await asyncio.gather(_timed(candidate_a_fn), _timed(candidate_b_fn))
        wall_ms = max(1, int((time.monotonic() - t0) * 1000))
        serial_ms = ms_a + ms_b
        return {
            'ticket_id': ticket_id,
            'mode': 'blind_parallel',
            'candidates': {'A': res_a, 'B': res_b},
            'wall_clock_ms': wall_ms,
            'serial_equivalent_ms': serial_ms,
            'speedup_ratio': round(serial_ms / float(wall_ms), 2),
        }


class StewardAnalyzer:
    """旁路异步管家分析器（0 秒阻塞主链路）：退回规则沉淀、PR 审计分流、30 天路由建议。"""

    @staticmethod
    def classify_pr_audit_comments(comments: list[dict[str, Any]]) -> dict[str, Any]:
        """将推送 GitHub 后的 Codex 审计意见分流为「分支内自动快修」vs「产品取舍交人拍板」。"""
        auto_fix: list[dict[str, Any]] = []
        needs_human: list[dict[str, Any]] = []
        tradeoff_keywords = ('产品', '取舍', '交互方向', '定价', '权限扩大', '删除数据', '合并 main', '方案选型')
        for idx, row in enumerate(comments or [], 1):
            text = str(row.get('body') or row.get('text') or '').strip()
            if not text:
                continue
            item = {
                'id': str(row.get('id') or f'audit-{idx}'),
                'path': str(row.get('path') or ''),
                'summary': text[:200],
            }
            if any(kw in text for kw in tradeoff_keywords):
                needs_human.append(item)
            else:
                auto_fix.append(item)
        return {
            'auto_fix_defects': auto_fix,
            'human_tradeoffs': needs_human,
            'can_auto_repair_branch': bool(auto_fix) and not needs_human,
        }

    @staticmethod
    def distill_insights(
        *,
        return_annotations: list[str] | None = None,
        team_stats: dict[str, Any] | None = None,
        pr_audit_comments: list[dict[str, Any]] | None = None,
    ) -> list[StewardInsight]:
        """从历史退回批注、30 天统计与 PR 审计中提炼可一键采纳的旁路复盘洞察。"""
        insights: list[StewardInsight] = []

        # 1. 高频退回批注沉淀为候选默认规则（出现 >= 2 次才推荐，绝不擅自写入）
        normalized: Counter[str] = Counter()
        examples: dict[str, str] = {}
        for raw in (return_annotations or []):
            text = str(raw or '').strip()
            if len(text) < 4:
                continue
            key = text[:32]
            normalized[key] += 1
            examples.setdefault(key, text[:160])
        for key, count in normalized.most_common(3):
            if count >= 2:
                insights.append(StewardInsight(
                    insight_id='rule-' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:8],
                    kind='repeated_feedback_rule',
                    title=f'检测到同类退回要求出现 {count} 次，建议沉淀为默认模板条款',
                    rationale=f'历史退回原话：「{examples[key]}」',
                    evidence_count=count,
                    suggested_action='一键加入默认快捷模板与前置确认默认项（经本人采纳才生效）',
                    auto_applicable=False,
                    payload={'rule_text': examples[key]},
                ))

        # 2. 基于近 30 天小队统计识别高返修/慢速组合
        combos = (team_stats or {}).get('combos') or []
        if len(combos) >= 2:
            ranked = sorted(
                combos,
                key=lambda c: (float(c.get('first_pass_rate') or 0.0), -float(c.get('avg_duration_seconds') or 9999.0)),
                reverse=True,
            )
            best, worst = ranked[0], ranked[-1]
            best_rate = int(round(float(best.get('first_pass_rate') or 0.0) * 100))
            worst_rate = int(round(float(worst.get('first_pass_rate') or 0.0) * 100))
            if best_rate - worst_rate >= 15:
                insights.append(StewardInsight(
                    insight_id='route-opt-30d',
                    kind='routing_optimization',
                    title=f'建议将常规工单默认切至「{best.get("label") or best.get("combo")}」',
                    rationale=f'近 30 天一次通过率 {best_rate}% vs 末尾组合 {worst_rate}%，可减少返修与等待耗时。',
                    evidence_count=int(best.get('runs') or 1),
                    suggested_action='设为 Super-Router 默认优先路由',
                    auto_applicable=False,
                    payload={'recommended_combo': best.get('combo') or best.get('label')},
                ))

        # 3. PR 审计分流提示
        if pr_audit_comments:
            triaged = StewardAnalyzer.classify_pr_audit_comments(pr_audit_comments)
            insights.append(StewardInsight(
                insight_id='pr-audit-triage',
                kind='pr_audit_triage',
                title=(
                    f'PR 审计分流：{len(triaged["auto_fix_defects"])} 条明确缺陷可分支内快修，'
                    f'{len(triaged["human_tradeoffs"])} 条取舍需你拍板'
                ),
                rationale='推送后由旁路管家自动拆分缺陷与取舍，避免人工反复搬运审计意见。',
                evidence_count=len(pr_audit_comments),
                suggested_action='启动分支内局部快修并重跑本地回归与隐私检查',
                auto_applicable=triaged['can_auto_repair_branch'],
                payload=triaged,
            ))

        return insights

    @staticmethod
    async def distill_insights_with_agy_cli(
        *,
        allow_model_input: bool = False,
        return_annotations: list[str] | None = None,
        team_stats: dict[str, Any] | None = None,
        pr_audit_comments: list[dict[str, Any]] | None = None,
        cli_backend: Any = None,
        timeout_seconds: float = 90.0,
    ) -> list[StewardInsight]:
        """使用免 API Key 的本机 agy CLI 驱动旁路 Steward 管家输出候选复盘洞察（须显式授权，采纳由本人确认）。"""
        if allow_model_input is not True:
            raise ValueError('Antigravity CLI 管家分析需要本次模型输入授权')
        timeout_seconds = validate_timeout_seconds(timeout_seconds, maximum=120.0)
        from .cli_backend import AgyCliBackend

        cli = cli_backend if cli_backend is not None else AgyCliBackend()
        receipt = await asyncio.wait_for(cli.run_steward_triage(
            allow_model_input=True,
            return_annotations=return_annotations,
            pr_audit_comments=pr_audit_comments,
            team_stats=team_stats,
            timeout_seconds=timeout_seconds,
        ), timeout=timeout_seconds)
        out = receipt.structured_output
        insights: list[StewardInsight] = []
        for idx, rule_text in enumerate(out.get('candidate_rules') or [], 1):
            text = str(rule_text or '').strip()
            if not text:
                continue
            insights.append(StewardInsight(
                insight_id=f'agy-rule-{idx}',
                kind='repeated_feedback_rule',
                title=f'Antigravity 管家提炼候选规则 #{idx}',
                rationale=text,
                evidence_count=len(return_annotations or []),
                suggested_action='加入默认快捷模板候选（经本人采纳才生效）',
                auto_applicable=False,
                payload={'rule_text': text, 'model': receipt.model, 'conversation_id': receipt.conversation_id},
            ))
        rec = str(out.get('routing_recommendation') or '').strip()
        if rec:
            insights.append(StewardInsight(
                insight_id='agy-route-opt',
                kind='routing_optimization',
                title='Antigravity 管家 30 天路由建议',
                rationale=rec,
                evidence_count=len((team_stats or {}).get('combos') or []),
                suggested_action='设为 Super-Router 候选路由（经本人确认）',
                auto_applicable=False,
                payload={'recommendation': rec, 'model': receipt.model},
            ))
        defects = [str(x).strip() for x in (out.get('auto_fix_defects') or []) if str(x).strip()]
        tradeoffs = [str(x).strip() for x in (out.get('human_tradeoffs') or []) if str(x).strip()]
        if defects or tradeoffs:
            insights.append(StewardInsight(
                insight_id='agy-pr-audit',
                kind='pr_audit_triage',
                title=f'PR 审计分流建议：{len(defects)} 条快修候选，{len(tradeoffs)} 条需确认',
                rationale=f'Antigravity CLI ({receipt.model}) 根据本次审计意见提出分流建议。',
                evidence_count=len(pr_audit_comments or []),
                suggested_action='由本人复核分流建议并确认后续处理',
                auto_applicable=False,
                payload={'auto_fix_defects': defects, 'human_tradeoffs': tradeoffs, 'model': receipt.model},
            ))
        return insights
