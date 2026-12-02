"""AGY SuperAgent 结构化数据契约与校验规则。

同时提供：
1. 标准库 dataclass + 确定性校验（在系统 Python 3.9 无第三方依赖下 100% 可用）；
2. 动态 Pydantic v2 Model（在安装了 pydantic + google-antigravity 的环境中直接传给
   LocalAgentConfig(response_schema=...) 强制结构化输出）。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import PureWindowsPath
from typing import Any
from unicodedata import normalize

MAX_CONTRAST_SUMMARY_CHARS = 400
MAX_LOAD_BEARING_QUESTIONS = 4
MAX_CONFIRMATION_ROUNDS = 2
MAX_CORE_DIFFS = 3
MAX_PARALLEL_PACKAGES = 4

TRIAGE_TIERS = ('L0_AUTO_DEFAULT', 'L1_ASSUMPTION_LOG', 'L2_LOAD_BEARING')
MANDATE_TIERS = ('L0', 'L1', 'L2')
CONTRAST_MODES = ('skip', 'spec_slice_parallel', 'blind_parallel')


def _clean_text(value: Any, *, field_name: str, max_chars: int, allow_empty: bool = False) -> str:
    text = str(value or '').strip()
    if not allow_empty and not text:
        raise ValueError(f'{field_name} 不能为空')
    if len(text) > max_chars:
        text = text[:max_chars - 1].rstrip() + '…'
    return text


def _clean_list(values: Any, *, limit: int = 12, item_limit: int = 240) -> list[str]:
    if not values:
        return []
    result: list[str] = []
    for item in list(values)[:limit]:
        text = str(item or '').strip()
        if text:
            result.append(text[:item_limit])
    return result


@dataclass
class ReconFact:
    fact_id: str
    category: str  # repo_structure | policy_rule | local_ref | history_preference | stats
    summary: str
    source: str
    confidence: str = 'high'

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TriageItem:
    item_id: str
    topic: str
    tier: str  # L0_AUTO_DEFAULT | L1_ASSUMPTION_LOG | L2_LOAD_BEARING
    reversibility: str  # trivial | moderate | irreversible
    reason: str
    default_decision: str = ''
    anchor_ref: str = ''
    needs_contrast: bool = False

    def __post_init__(self) -> None:
        if self.tier not in TRIAGE_TIERS:
            raise ValueError(f'无效分桶级别: {self.tier}')
        self.topic = _clean_text(self.topic, field_name='topic', max_chars=160)
        self.reason = _clean_text(self.reason, field_name='reason', max_chars=300)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ContrastOption:
    option_id: str
    stance: str  # builder | challenger
    label: str
    core_claim: str
    tradeoff: str
    biggest_risk: str
    mini_spec: str = ''
    recommended: bool = False
    elapsed_ms: int = 0

    def __post_init__(self) -> None:
        self.option_id = _clean_text(self.option_id, field_name='option_id', max_chars=48)
        self.label = _clean_text(self.label, field_name='label', max_chars=80)
        self.core_claim = _clean_text(self.core_claim, field_name='core_claim', max_chars=MAX_CONTRAST_SUMMARY_CHARS)
        self.tradeoff = _clean_text(self.tradeoff, field_name='tradeoff', max_chars=240)
        self.biggest_risk = _clean_text(self.biggest_risk, field_name='biggest_risk', max_chars=240)
        self.mini_spec = _clean_text(self.mini_spec, field_name='mini_spec', max_chars=400, allow_empty=True)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SpecContrastSlice:
    slice_id: str
    topic: str
    converged: bool
    needs_human_decision: bool
    recommended_option_id: str
    arbitration_reason: str
    core_diffs: list[str] = field(default_factory=list)
    merged_guardrails: list[str] = field(default_factory=list)
    options: list[ContrastOption] = field(default_factory=list)
    wall_clock_ms: int = 0
    serial_equivalent_ms: int = 0

    def __post_init__(self) -> None:
        self.core_diffs = _clean_list(self.core_diffs, limit=MAX_CORE_DIFFS, item_limit=180)
        self.merged_guardrails = _clean_list(self.merged_guardrails, limit=6, item_limit=180)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data['options'] = [opt.to_dict() if isinstance(opt, ContrastOption) else opt for opt in self.options]
        return data


@dataclass
class DecisionQuestion:
    question_id: str
    title: str
    why_it_matters: str
    recommended_option_id: str
    options: list[dict[str, Any]] = field(default_factory=list)
    anchor_ref: str = ''
    contrast_diffs: list[str] = field(default_factory=list)
    allow_custom_note: bool = True

    def __post_init__(self) -> None:
        self.question_id = _clean_text(self.question_id, field_name='question_id', max_chars=64)
        self.title = _clean_text(self.title, field_name='title', max_chars=160)
        self.why_it_matters = _clean_text(self.why_it_matters, field_name='why_it_matters', max_chars=240)
        if not self.options:
            raise ValueError(f'决策题 {self.question_id} 至少需要 1 个结构化选项')
        option_ids = [str(opt.get('id') or '') for opt in self.options]
        if self.recommended_option_id not in option_ids:
            self.recommended_option_id = option_ids[0]
        self.contrast_diffs = _clean_list(self.contrast_diffs, limit=MAX_CORE_DIFFS, item_limit=180)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BatchedDecisionBoard:
    board_id: str
    ticket_id: str
    ticket_revision: int
    round_index: int
    max_rounds: int
    summary_line: str
    skeleton_preview: list[str] = field(default_factory=list)
    auto_resolved_facts: list[ReconFact] = field(default_factory=list)
    auto_defaults: list[TriageItem] = field(default_factory=list)
    assumption_log: list[TriageItem] = field(default_factory=list)
    load_bearing_questions: list[DecisionQuestion] = field(default_factory=list)
    contrast_slices: list[SpecContrastSlice] = field(default_factory=list)
    deferred_question_count: int = 0
    requires_human_confirmation: bool = False
    one_click_recommended_payload: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_confirmation_limits(self.round_index, self.max_rounds, self.load_bearing_questions)
        ids = [q.question_id for q in self.load_bearing_questions]
        if len(ids) != len(set(ids)):
            raise ValueError('确认问题编号不可重复')
        if not self.one_click_recommended_payload:
            self.one_click_recommended_payload = {
                q.question_id: q.recommended_option_id for q in self.load_bearing_questions
            }
        self.requires_human_confirmation = bool(self.load_bearing_questions)

    def to_dict(self) -> dict[str, Any]:
        return {
            'board_id': self.board_id,
            'ticket_id': self.ticket_id,
            'ticket_revision': self.ticket_revision,
            'round_index': self.round_index,
            'max_rounds': self.max_rounds,
            'summary_line': self.summary_line,
            'skeleton_preview': list(self.skeleton_preview),
            'auto_resolved_facts': [f.to_dict() if isinstance(f, ReconFact) else f for f in self.auto_resolved_facts],
            'auto_defaults': [d.to_dict() if isinstance(d, TriageItem) else d for d in self.auto_defaults],
            'assumption_log': [a.to_dict() if isinstance(a, TriageItem) else a for a in self.assumption_log],
            'load_bearing_questions': [q.to_dict() if isinstance(q, DecisionQuestion) else q for q in self.load_bearing_questions],
            'contrast_slices': [c.to_dict() if isinstance(c, SpecContrastSlice) else c for c in self.contrast_slices],
            'deferred_question_count': self.deferred_question_count,
            'requires_human_confirmation': self.requires_human_confirmation,
            'one_click_recommended_payload': dict(self.one_click_recommended_payload),
        }


def validate_confirmation_limits(round_index: int, max_rounds: int, questions: list[Any]) -> None:
    if (type(round_index) is not int or type(max_rounds) is not int
            or not 1 <= round_index <= max_rounds <= MAX_CONFIRMATION_ROUNDS):
        raise ValueError(f'确认轮次必须在 1..{MAX_CONFIRMATION_ROUNDS} 之间')
    if not isinstance(questions, list) or len(questions) > MAX_LOAD_BEARING_QUESTIONS:
        raise ValueError(f'单轮承重墙确认题不可超过 {MAX_LOAD_BEARING_QUESTIONS} 题')


@dataclass
class ConfirmedDecisionRecord:
    board_id: str
    ticket_id: str
    ticket_revision: int
    used_all_recommended: bool
    answers: dict[str, str]
    custom_notes: dict[str, str] = field(default_factory=dict)
    accepted_assumptions: list[str] = field(default_factory=list)
    formatted_clarification_text: str = ''

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WorkPackageNode:
    package_id: str
    title: str
    capability: str  # backend | frontend | docs | verification | general
    write_paths: list[str]
    read_paths: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    agent_runtime: str = 'agy_sdk'
    model_hint: str | None = None
    effort: str = 'medium'
    mandate_tier: str = 'L0'
    acceptance_focus: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.package_id = _clean_text(self.package_id, field_name='package_id', max_chars=48)
        self.title = _clean_text(self.title, field_name='title', max_chars=120)
        if self.mandate_tier not in MANDATE_TIERS:
            raise ValueError(f'无效授权等级: {self.mandate_tier}')
        if not isinstance(self.write_paths, list) or not self.write_paths:
            raise ValueError(f'工作包 {self.package_id} 必须声明至少一个写入路径前缀')
        self.write_paths = [normalize_work_path(path) for path in self.write_paths]

    def validate_reported_files(self, files: Any) -> None:
        if not isinstance(files, list):
            raise ValueError(f'工作包 {self.package_id} 的写入清单必须是列表')
        scopes = [normalize_work_path(path) for path in self.write_paths]
        for raw_path in files:
            path = normalize_work_path(raw_path)
            if not any(path == scope or path.startswith(scope + '/') for scope in scopes):
                raise ValueError(f'工作包 {self.package_id} 报告了写入范围外的文件')

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def normalize_work_path(path: str) -> str:
    if not isinstance(path, str) or not path or path != path.strip() or any(ord(ch) < 32 for ch in path):
        raise ValueError('工作包路径必须是有效的相对路径')
    relative = path.replace(chr(92), '/')
    parts = [part for part in relative.split('/') if part not in ('', '.')]
    if (relative.startswith('/') or PureWindowsPath(relative).drive or not parts
            or any(part.endswith(('.', ' ')) or ':' in part or part.casefold() == '.git' for part in parts)):
        raise ValueError('工作包路径超出可写范围')
    return normalize('NFC', '/'.join(parts))


def _paths_overlap(left: str, right: str) -> bool:
    a = normalize_work_path(left).casefold()
    b = normalize_work_path(right).casefold()
    return a == b or a.startswith(b + '/') or b.startswith(a + '/')


@dataclass
class WorkPackageDAG:
    dag_id: str
    contrast_mode: str  # skip | spec_slice_parallel | blind_parallel
    packages: list[WorkPackageNode] = field(default_factory=list)
    shadow_verifier_enabled: bool = True
    estimated_serial_depth: int = 2
    routing_rationale: str = ''

    def __post_init__(self) -> None:
        if self.contrast_mode not in CONTRAST_MODES:
            raise ValueError(f'无效对比模式: {self.contrast_mode}')
        self.validate_dag()

    def validate_dag(self) -> None:
        if not 1 <= len(self.packages) <= MAX_PARALLEL_PACKAGES:
            raise ValueError(f'工作包数量必须在 1..{MAX_PARALLEL_PACKAGES} 之间')
        for pkg in self.packages:
            if not isinstance(pkg.write_paths, list) or not pkg.write_paths:
                raise ValueError(f'工作包 {pkg.package_id} 必须声明至少一个写入路径前缀')
            for path in pkg.write_paths:
                normalize_work_path(path)
        by_id = {pkg.package_id: pkg for pkg in self.packages}
        if len(by_id) != len(self.packages):
            raise ValueError('工作包 ID 不可重复')
        if self.shadow_verifier_enabled and 'shadow-verifier' in by_id:
            raise ValueError('工作包 ID 不可占用影子取证分支名称')
        # 1. 验证依赖存在且无环
        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(node_id: str) -> None:
            if node_id in visiting:
                raise ValueError(f'工作包依赖存在环: {node_id}')
            if node_id in visited:
                return
            visiting.add(node_id)
            for dep in by_id[node_id].depends_on:
                if dep not in by_id:
                    raise ValueError(f'工作包 {node_id} 依赖不存在的前置包: {dep}')
                dfs(dep)
            visiting.remove(node_id)
            visited.add(node_id)

        for pkg_id in by_id:
            dfs(pkg_id)

        # 2. 验证任何可并行工作包之间写入域严格不重叠
        ancestors: dict[str, set[str]] = {}

        def get_ancestors(node_id: str) -> set[str]:
            if node_id in ancestors:
                return ancestors[node_id]
            result: set[str] = set()
            for dep in by_id[node_id].depends_on:
                result.add(dep)
                result |= get_ancestors(dep)
            ancestors[node_id] = result
            return result

        pkg_list = list(self.packages)
        for i in range(len(pkg_list)):
            for j in range(i + 1, len(pkg_list)):
                left, right = pkg_list[i], pkg_list[j]
                ordered = (left.package_id in get_ancestors(right.package_id)
                           or right.package_id in get_ancestors(left.package_id))
                if ordered:
                    continue
                for lp in left.write_paths:
                    for rp in right.write_paths:
                        if _paths_overlap(lp, rp):
                            raise ValueError(
                                f'并行工作包 {left.package_id} ({lp}) 与 {right.package_id} ({rp}) 存在写入域重叠'
                            )

    def to_dict(self) -> dict[str, Any]:
        return {
            'dag_id': self.dag_id,
            'contrast_mode': self.contrast_mode,
            'packages': [p.to_dict() for p in self.packages],
            'shadow_verifier_enabled': self.shadow_verifier_enabled,
            'estimated_serial_depth': self.estimated_serial_depth,
            'routing_rationale': self.routing_rationale,
        }


@dataclass
class ShadowVerifyReport:
    passed: bool
    prewarm_checks_ready: list[str] = field(default_factory=list)
    evidence_summary: str = ''
    blocking_defects: list[dict[str, Any]] = field(default_factory=list)
    assumption_warnings: list[str] = field(default_factory=list)
    remediation_packages: list[str] = field(default_factory=list)
    prewarm_ms: int = 0
    verify_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StewardInsight:
    insight_id: str
    kind: str  # repeated_feedback_rule | routing_optimization | pr_audit_triage | watchdog_alert
    title: str
    rationale: str
    evidence_count: int = 1
    suggested_action: str = ''
    auto_applicable: bool = False
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SuperAgentPlan:
    ticket_id: str
    mandate_tier: str
    decision_board: BatchedDecisionBoard
    dag: WorkPackageDAG
    selected_models_note: str = ''

    def to_dict(self) -> dict[str, Any]:
        return {
            'ticket_id': self.ticket_id,
            'mandate_tier': self.mandate_tier,
            'decision_board': self.decision_board.to_dict(),
            'dag': self.dag.to_dict(),
            'selected_models_note': self.selected_models_note,
        }


def get_pydantic_schemas() -> dict[str, Any]:
    """当环境安装 pydantic 时，返回可供 AGY SDK LocalAgentConfig(response_schema=...) 使用的强类型模型。"""
    try:
        from pydantic import BaseModel, Field
    except ImportError:
        return {}

    class ContrastOptionModel(BaseModel):
        option_id: str = Field(..., max_length=48)
        stance: str = Field(..., description='builder 或 challenger')
        label: str = Field(..., max_length=80)
        core_claim: str = Field(..., max_length=MAX_CONTRAST_SUMMARY_CHARS)
        tradeoff: str = Field(..., max_length=240)
        biggest_risk: str = Field(..., max_length=240)
        mini_spec: str = Field(default='', max_length=400)

    class TriageItemModel(BaseModel):
        item_id: str
        topic: str = Field(..., max_length=160)
        tier: str = Field(..., description='L0_AUTO_DEFAULT | L1_ASSUMPTION_LOG | L2_LOAD_BEARING')
        reversibility: str = Field(..., description='trivial | moderate | irreversible')
        reason: str = Field(..., max_length=300)
        default_decision: str = ''
        anchor_ref: str = ''
        needs_contrast: bool = False

    class DecisionBoardModel(BaseModel):
        summary_line: str = Field(..., max_length=240)
        skeleton_preview: list[str] = Field(default_factory=list, max_length=8)
        triaged_items: list[TriageItemModel] = Field(default_factory=list, max_length=12)

    class ShadowVerifyModel(BaseModel):
        passed: bool
        prewarm_checks_ready: list[str] = Field(default_factory=list)
        evidence_summary: str = Field(..., max_length=800)
        blocking_defects: list[dict[str, str]] = Field(default_factory=list)
        assumption_warnings: list[str] = Field(default_factory=list)
        remediation_packages: list[str] = Field(default_factory=list)

    class StewardInsightListModel(BaseModel):
        insights: list[dict[str, Any]] = Field(default_factory=list, max_length=8)

    return {
        'ContrastOptionModel': ContrastOptionModel,
        'TriageItemModel': TriageItemModel,
        'DecisionBoardModel': DecisionBoardModel,
        'ShadowVerifyModel': ShadowVerifyModel,
        'StewardInsightListModel': StewardInsightListModel,
    }
