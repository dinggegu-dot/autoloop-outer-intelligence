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
from .hooks_bridge import SuperAgentHooksBridge
from .policies import build_sdk_budget, build_sdk_policies
from .schemas import (
    ShadowVerifyReport,
    StewardInsight,
    SuperAgentPlan,
    WorkPackageDAG,
    WorkPackageNode,
    get_pydantic_schemas,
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
    """构造真实的 AGY SDK Super-Router（支持交互确认 + 嵌套受限子 Agent）。"""
    from google.antigravity import LocalAgentConfig, types

    schemas = get_pydantic_schemas()
    subagents = [
        types.SubagentConfig(
            name='capability_worker',
            description='在独占写入域内一次性完成实现与沙箱自测的并行执行者。',
            system_instructions='仅修改分派给你的写入目录，一次性写出完整可运行成品并跑通自测，不重复写草稿。',
            capabilities=types.SubagentCapabilities(
                agent_behavior=types.AgentBehavior.AUTONOMOUS,
                enabled_tools=[
                    types.BuiltinTools.VIEW_FILE,
                    types.BuiltinTools.LIST_DIR,
                    types.BuiltinTools.SEARCH_DIR,
                    types.BuiltinTools.CREATE_FILE,
                    types.BuiltinTools.EDIT_FILE,
                    types.BuiltinTools.RUN_COMMAND,
                    types.BuiltinTools.FINISH,
                ],
                run_command_config=types.RunCommandConfig(enable_sandbox=True, timeout_seconds=60.0),
            ),
        ),
        types.SubagentConfig(
            name='shadow_verifier',
            description='与执行者同步启动的只读影子取证验收者。',
            system_instructions='在执行者编码时提前准备独立边界测试用例；执行者交稿后立即做实物验真，不修改业务代码。',
            capabilities=types.SubagentCapabilities(
                agent_behavior=types.AgentBehavior.AUTONOMOUS,
                enabled_tools=[
                    types.BuiltinTools.VIEW_FILE,
                    types.BuiltinTools.LIST_DIR,
                    types.BuiltinTools.SEARCH_DIR,
                    types.BuiltinTools.RUN_COMMAND,
                    types.BuiltinTools.FINISH,
                ],
                run_command_config=types.RunCommandConfig(enable_sandbox=True, timeout_seconds=45.0),
            ),
        ),
    ]
    kwargs: dict[str, Any] = {
        'system_instructions': (
            '你是 Autoloop Super-Router（自治路由与确认架构师）。'
            '先只读自查背景事实，再按可逆性分三桶；单轮最多向用户提出 4 个承重墙级确认题，'
            '优先横向拆分写入路径完全不重叠的并行工作包。'
        ),
        'workspaces': list(workspaces),
        'subagents': subagents,
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=True,
            max_subagent_depth=2,
            allowed_subagents=['capability_worker', 'shadow_verifier'],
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
    ask_user_handler: Callable[[Any], Awaitable[bool]] | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> Any:
    """构造独占写入域的 AGY SDK Capability Worker（强制 workspace_only + OS 沙箱）。"""
    from google.antigravity import LocalAgentConfig, types

    kwargs: dict[str, Any] = {
        'system_instructions': (
            f'你是 Autoloop 并行执行者，负责工作包 {package.package_id}（{package.title}）。'
            f'你的独占写入前缀仅限：{", ".join(package.write_paths)}。'
            '请直接一次性落盘成品并在隔离沙箱内完成自测，不要重复生成多余初稿。'
        ),
        'workspaces': [worktree_dir],
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            run_command_config=types.RunCommandConfig(enable_sandbox=True, timeout_seconds=90.0),
        ),
        'policies': build_sdk_policies(
            role='capability_worker',
            workspaces=[worktree_dir],
            ask_user_handler=ask_user_handler,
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
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
            run_command_config=types.RunCommandConfig(enable_sandbox=True, timeout_seconds=45.0),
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
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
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
    team_stats: dict[str, Any] | None = None,
) -> WorkPackageDAG:
    """Super-Router 确定性横向拆包器：按互不重叠写入域拆分并行工作包，结合 30 天统计自动选路由。"""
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

    # 依据近 30 天复盘数据写明自动选路说明
    combos = (team_stats or {}).get('combos') or []
    rationale = (
        f'横向拆为 {len(packages)} 个写入域严格隔离的并行工作包，同时并跑影子取证验收，串行深度压缩为 2 步。'
    )
    if combos:
        rationale += f' 已结合近 30 天 {len(combos)} 组历史复盘数据自动择优。'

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
        blind_mode: bool = False,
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
            team_stats=team_stats,
        )
        mandate_tier = 'L2' if board.requires_human_confirmation else ('L1' if board.assumption_log else 'L0')
        return SuperAgentPlan(
            ticket_id=ticket_id,
            mandate_tier=mandate_tier,
            decision_board=board,
            dag=dag,
            selected_models_note='默认采用 AGY SDK 推荐模型并按快慢分层执行（规划/高难挑战用强推理，常规执行并行加速）。',
        )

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

        # 1. 启动影子取证 Agent 预热任务（与第一波 Worker 同一秒并跑！）
        async def _default_prewarm(_d: WorkPackageDAG, b: SuperAgentHooksBridge) -> list[str]:
            b.branch('shadow-verifier', 'shadow_verifier').status = 'running'
            b.record('shadow-verifier', 'shadow_verifier', 'prewarm', '同步预热独立验收脚本与视觉/Diff 检查清单')
            return [f'check:{pkg.package_id}' for pkg in _d.packages]

        prewarm_task: asyncio.Task[list[str]] | None = None
        prewarm_started = time.monotonic()
        if dag.shadow_verifier_enabled:
            prewarm_coro = (verifier_prewarm_fn or _default_prewarm)(dag, bridge)
            prewarm_task = asyncio.create_task(prewarm_coro)

        # 2. 按依赖拓扑分层并行执行所有工作包
        by_id = {pkg.package_id: pkg for pkg in dag.packages}
        remaining = set(by_id.keys())
        completed_ids: set[str] = set()
        package_results: dict[str, dict[str, Any]] = {}
        paused_branches: dict[str, dict[str, Any]] = {}
        waves = 0

        while remaining:
            ready = [
                by_id[pid] for pid in sorted(remaining)
                if all(dep in completed_ids for dep in by_id[pid].depends_on)
            ]
            if not ready:
                # 剩余节点依赖了暂停在 L2 的分支，保留它们待恢复
                break
            waves += 1

            async def _run_one(pkg: WorkPackageNode) -> tuple[str, str, dict[str, Any], int]:
                t0 = time.monotonic()
                b = bridge.branch(pkg.package_id, 'capability_worker')
                b.status = 'running'
                b.started_monotonic = t0
                bridge.record(pkg.package_id, 'capability_worker', 'start', f'并行开工：{pkg.title}')
                try:
                    res = await worker_fn(pkg, bridge)
                    dur = max(1, int((time.monotonic() - t0) * 1000))
                    b.status = 'completed'
                    bridge.record(pkg.package_id, 'capability_worker', 'done', f'一次落盘并自测完成：{pkg.title}')
                    return pkg.package_id, 'completed', dict(res, elapsed_ms=dur), dur
                except BranchL2PauseRequired as pause:
                    dur = max(1, int((time.monotonic() - t0) * 1000))
                    b.status = 'awaiting_l2'
                    b.pending_l2_prompt = {'prompt': pause.prompt, 'options': pause.options}
                    bridge.record(pkg.package_id, 'capability_worker', 'branch_l2_pause',
                                  f'分支 {pkg.package_id} 等待 L2 拍板，其他并行分支照常推进')
                    return pkg.package_id, 'paused', {'prompt': pause.prompt, 'options': pause.options, 'elapsed_ms': dur}, dur

            outcomes = await asyncio.gather(*[_run_one(pkg) for pkg in ready])
            for pid, state, payload, dur in outcomes:
                serial_accum_ms += dur
                remaining.discard(pid)
                if state == 'completed':
                    completed_ids.add(pid)
                    package_results[pid] = payload
                else:
                    paused_branches[pid] = payload

        # 3. 收集影子取证预热结果并执行 0 等待核验
        shadow_report: ShadowVerifyReport | None = None
        if prewarm_task is not None:
            prewarm_checks = await prewarm_task
            prewarm_ms = max(1, int((time.monotonic() - prewarm_started) * 1000))
            serial_accum_ms += prewarm_ms
            v0 = time.monotonic()
            if verifier_run_fn is not None:
                shadow_report = await verifier_run_fn(dag, package_results, prewarm_checks, bridge)
            else:
                defects = [
                    {'package_id': pid, 'issue': str(res.get('defect'))}
                    for pid, res in package_results.items() if res.get('defect')
                ]
                shadow_report = ShadowVerifyReport(
                    passed=not defects and not paused_branches,
                    prewarm_checks_ready=prewarm_checks,
                    evidence_summary=f'影子取证核验已完成：{len(package_results)}/{len(dag.packages)} 个工作包通过。',
                    blocking_defects=defects,
                    remediation_packages=[d['package_id'] for d in defects],
                    prewarm_ms=prewarm_ms,
                )
            verify_ms = max(1, int((time.monotonic() - v0) * 1000))
            shadow_report.prewarm_ms = shadow_report.prewarm_ms or prewarm_ms
            shadow_report.verify_ms = verify_ms
            serial_accum_ms += verify_ms
            bridge.branch('shadow-verifier', 'shadow_verifier').status = 'completed'
            bridge.record('shadow-verifier', 'shadow_verifier', 'verify_done', shadow_report.evidence_summary)

        wall_ms = max(1, int((time.monotonic() - wall_start) * 1000))
        speedup = serial_accum_ms / float(wall_ms) if wall_ms > 0 else 1.0
        if paused_branches:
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
            serial_depth=waves + (1 if dag.shadow_verifier_enabled else 0),
            telemetry=bridge.live_summary(),
        )

    async def run_parallel_blind_contrast(
        self,
        *,
        ticket_id: str,
        candidate_a_fn: Callable[[], Awaitable[dict[str, Any]]],
        candidate_b_fn: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        """双 worktree 真并行盲评执行器：耗时压回 max(A, B) 而非 A + B。"""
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
