"""五步复杂任务确认漏斗（Pre-flight Confirmation Funnel）。

将「接单澄清 + 合同审批 + 方案选方向」三次打断融合成唯一一次 30 秒结构化决策板：
1. 静默侦察（recon.py）：先自动查明事实与历史偏好，附带出处；
2. 可逆性分三桶：L0 自动默认 / L1 假设账本 / L2 承重墙分叉（硬上限单轮 <= 4 题，最多 2 轮）；
3. 具象骨架预览 + 联动 20 秒并发决策断面对比（确认与对比合体）；
4. 一次性结构化决策板（每题默认预选推荐项 + 顶部「全部按推荐方案直接开工」一键载荷）；
5. 统一渲染为桌面原单卡片 & 飞书点选卡，并将用户确认结果冻结为 ConfirmedDecisionRecord。
"""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

from .recon import run_silent_recon
from .schemas import (
    BatchedDecisionBoard,
    ConfirmedDecisionRecord,
    DecisionQuestion,
    MAX_CONFIRMATION_ROUNDS,
    MAX_LOAD_BEARING_QUESTIONS,
    ReconFact,
    SpecContrastSlice,
    TriageItem,
    validate_confirmation_limits,
)
from .spec_contrast import (
    CONTRAST_BACKENDS,
    LIVE_CONTRAST_BACKENDS,
    ContrastRunner,
    run_parallel_spec_contrast,
    validate_timeout_seconds,
)


def _build_skeleton_preview(goal_text: str, facts: list[ReconFact]) -> list[str]:
    text = str(goal_text or '').strip()
    low = text.lower()
    lines: list[str] = []
    if any(k in low for k in ('页面', '前端', '界面', 'ui', '按钮', '看板', '卡片', '工作台')):
        lines.append('前端界面：统一 ES Module 组件内联展开，沿用现有 Light Odyssey 视觉与 SSE 实时流')
    if any(k in low for k in ('agent', 'superagent', 'router', 'sdk', '并行', '编排', '接口', '后端', 'api', '检索')):
        lines.append('编排与后端：保留 SQLite 账本与授权门禁，新增独立模块承载并行执行与结构化契约')
    if any(k in low for k in ('飞书', 'feishu', '双端', '推送', '早报')):
        lines.append('双端同步：桌面原单与飞书点选卡共用同一份结构化决策载荷与版本绑定')
    if any(k in low for k in ('github', 'readme', '图片', '架构图', 'svg', 'pr')):
        lines.append('文档与交付：更新同步 SVG 架构图并直接内嵌 README 表面，推送前跑本地回归与隐私检查')
    if not lines:
        lines.append(f'交付骨架：围绕「{text[:60]}」按单一可验主路径完成产物落地与影子取证验收')
    if any(f.category == 'policy_rule' for f in facts):
        lines.append('红线守护：不动线上 8765 正式实例，不提交真实原件、个人资料与任何凭据')
    return lines[:6]


def _extract_candidate_unknowns(
    goal_text: str,
    acceptance_text: str,
    facts: list[ReconFact],
    *,
    explicit_unknowns: list[dict[str, Any]] | None = None,
) -> list[TriageItem]:
    if explicit_unknowns is not None:
        if not isinstance(explicit_unknowns, list):
            raise ValueError('待确认项必须是列表')
        items: list[TriageItem] = []
        for idx, raw in enumerate(explicit_unknowns, 1):
            if (not isinstance(raw, dict)
                    or any(type(value) is not (bool if key == 'needs_contrast' else str)
                           for key, value in raw.items())):
                raise ValueError('待确认项字段类型无效')
            items.append(TriageItem(
                item_id=str(raw.get('item_id') or f'unk-{idx}'),
                topic=raw.get('topic') or f'待确认项 {idx}',
                tier=raw.get('tier') or 'L1_ASSUMPTION_LOG',
                reversibility=raw.get('reversibility') or 'moderate',
                reason=raw.get('reason') or '需要确认边界或默认假设',
                default_decision=str(raw.get('default_decision') or ''),
                anchor_ref=str(raw.get('anchor_ref') or ''),
                needs_contrast=bool(raw.get('needs_contrast', False)),
            ))
        ids = [item.item_id for item in items]
        if (any(not key or key != key.strip() or len(key) > 64 for key in ids)
                or len(ids) != len(set(ids))):
            raise ValueError('待确认项编号无效或重复')
        return items

    text = f'{goal_text}\n{acceptance_text}'.strip()
    low = text.lower()
    fact_categories = {f.category for f in facts}
    items: list[TriageItem] = []

    # L0 自动默认项（可逆、改动成本极低，绝不占提问名额）
    items.append(TriageItem(
        item_id='auto-style-copy',
        topic='界面文案、字段命名与日志展示细节',
        tier='L0_AUTO_DEFAULT',
        reversibility='trivial',
        reason='属于纯展示层细节，事后可在 1 分钟内微调，无需阻塞开工。',
        default_decision='沿用现有工作台日常中文表达与 Light Odyssey 配色规范',
        anchor_ref='前端界面',
    ))
    if 'policy_rule' in fact_categories:
        items.append(TriageItem(
            item_id='auto-git-workflow',
            topic='分支提交与 GitHub 审计流程',
            tier='L0_AUTO_DEFAULT',
            reversibility='trivial',
            reason='已从 AGENTS.md 查明团队既定开发规范。',
            default_decision='独立可回退分支提交，推前仅跑本地回归与隐私检查，推后由 Codex 集中审计',
            anchor_ref='红线守护',
        ))

    # L1 假设账本项（不阻塞开工，交付时在 Diff 高亮复核）
    if len(text) >= 40:
        items.append(TriageItem(
            item_id='assume-compat',
            topic='旧工单与历史数据的向后兼容方式',
            tier='L1_ASSUMPTION_LOG',
            reversibility='moderate',
            reason='默认保持零破坏性增量字段，旧数据按只读兼容展示，交付时高亮核对。',
            default_decision='新增字段全部可选，不修改既有历史工单语义',
            anchor_ref='编排与后端',
        ))

    # L2 承重墙分叉项（真正影响架构、外部动作或重大体验取舍）
    is_complex = (
        len(text) >= 55
        or sum(1 for kw in ('重构', '架构', '多agent', 'superagent', '数据库', '双端', '飞书', '对比', '迁移', '权限', '上线', '并行') if kw in low) >= 2
    )
    if is_complex:
        items.append(TriageItem(
            item_id='lb-architecture-route',
            topic='核心实现架构与演进路线',
            tier='L2_LOAD_BEARING',
            reversibility='irreversible',
            reason='决定模块边界、返工代价与后续扩展上限，开工前确认一次最省时间。',
            default_decision='复用现有 SQLite 账本与统一前端，增量接入独立编排模块',
            anchor_ref='编排与后端',
            needs_contrast=True,
        ))
    if any(kw in low for kw in ('删除', '覆盖', '迁移', '线上', '8765', '正式', '外发', '付费', '合并 main')):
        items.append(TriageItem(
            item_id='lb-safety-boundary',
            topic='数据安全与正式环境操作边界',
            tier='L2_LOAD_BEARING',
            reversibility='irreversible',
            reason='涉及正式运行环境或不可逆操作，必须先明确 L2 人工门禁。',
            default_decision='全程在隔离分支与隔离临时目录验收，不直接改动正式环境或自动合并 main',
            anchor_ref='红线守护',
        ))
    if any(kw in low for kw in ('飞书', 'feishu', '双端')) and any(kw in low for kw in ('交互', '卡片', '早报', '推送', '确认')):
        items.append(TriageItem(
            item_id='lb-channel-sync',
            topic='桌面端与飞书端的操作分工范围',
            tier='L2_LOAD_BEARING',
            reversibility='irreversible',
            reason='影响飞书卡片字段与权限边界，需确认哪些操作允许在手机端一键完成。',
            default_decision='常规点选澄清与方向拍板支持桌面/飞书双端；扩大权限与默认小队配置留在桌面确认',
            anchor_ref='双端同步',
        ))
    if not acceptance_text.strip() and is_complex:
        items.append(TriageItem(
            item_id='lb-acceptance-bar',
            topic='本轮完成标准与自动验收深度',
            tier='L2_LOAD_BEARING',
            reversibility='irreversible',
            reason='未填写明确完成标准，先锁定“做到什么算过关”能避免交付后整轮返工。',
            default_decision='代码通过本地全量回归与隐私检查 + 影子取证 Agent 实测关键路径通过',
            anchor_ref='交付骨架',
        ))

    return items


async def build_decision_board(
    *,
    ticket_id: str,
    ticket_revision: int,
    goal_text: str,
    acceptance_text: str = '',
    repo_root: str | Path | None = None,
    local_references: list[dict[str, Any]] | None = None,
    recent_tickets: list[dict[str, Any]] | None = None,
    team_stats: dict[str, Any] | None = None,
    explicit_unknowns: list[dict[str, Any]] | None = None,
    round_index: int = 1,
    contrast_runner: ContrastRunner | None = None,
    use_live_sdk: bool = False,
    backend: str = 'deterministic',
    cli_backend: Any = None,
    contrast_timeout: float | None = None,
    allow_model_input: bool = False,
    blind_mode: bool = False,
    model: str | None = None,
    api_key: str | None = None,
) -> BatchedDecisionBoard:
    """执行五步复杂任务确认漏斗，输出单张批量结构化决策板。"""
    validate_confirmation_limits(round_index, MAX_CONFIRMATION_ROUNDS, [])
    if (type(blind_mode) is not bool or type(use_live_sdk) is not bool
            or type(backend) is not str or backend not in CONTRAST_BACKENDS):
        raise ValueError('决策断面对比开关参数无效')
    if contrast_timeout is not None:
        contrast_timeout = validate_timeout_seconds(contrast_timeout, maximum=120.0)
    wants_live = use_live_sdk or backend in LIVE_CONTRAST_BACKENDS
    if wants_live and (allow_model_input is not True or blind_mode):
        raise ValueError('在线决策断面对比需要本次模型输入授权，且仅用于普通对比')

    # Step 1: 静默只读侦察
    facts = run_silent_recon(
        goal_text=goal_text,
        repo_root=repo_root,
        local_references=local_references,
        recent_tickets=recent_tickets,
        team_stats=team_stats,
        blind_mode=blind_mode,
    )

    # Step 2: 可逆性三桶分类
    triaged = _extract_candidate_unknowns(
        goal_text, acceptance_text, facts, explicit_unknowns=explicit_unknowns
    )
    auto_defaults = [item for item in triaged if item.tier == 'L0_AUTO_DEFAULT']
    assumption_log = [item for item in triaged if item.tier == 'L1_ASSUMPTION_LOG']
    load_bearing = [item for item in triaged if item.tier == 'L2_LOAD_BEARING']

    # 严格控制单轮提问不超过 4 题；超出的延后到可能的第 2 轮微卡
    if len(load_bearing) > MAX_CONFIRMATION_ROUNDS * MAX_LOAD_BEARING_QUESTIONS:
        raise ValueError('待确认项超出两轮容量，请缩小本次工单范围')
    start = (round_index - 1) * MAX_LOAD_BEARING_QUESTIONS
    end = start + MAX_LOAD_BEARING_QUESTIONS
    active_lb = load_bearing[start:end]
    deferred_count = max(0, len(load_bearing) - end)

    # Step 3: 具象骨架预览 + 对路线分歧并发触发 20 秒决策断面对比
    skeleton = _build_skeleton_preview(goal_text, facts)
    recon_summary = '；'.join(f.summary for f in facts[:4])
    contrast_targets = [item for item in active_lb if item.needs_contrast and not blind_mode]
    contrast_by_item: dict[str, SpecContrastSlice] = {}
    contrast_slices: list[SpecContrastSlice] = []
    if contrast_targets:
        tasks = [
            asyncio.create_task(run_parallel_spec_contrast(
                item.topic,
                {
                    'goal_text': goal_text,
                    'acceptance_text': acceptance_text,
                    'recon_summary': recon_summary,
                    'constraints': item.reason,
                },
                runner=contrast_runner,
                use_live_sdk=use_live_sdk,
                backend=backend,
                cli_backend=cli_backend,
                allow_model_input=allow_model_input,
                timeout_seconds=contrast_timeout,
                model=model,
                api_key=api_key,
            ))
            for item in contrast_targets
        ]
        try:
            slices = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        for item, sl in zip(contrast_targets, slices):
            contrast_by_item[item.item_id] = sl
            contrast_slices.append(sl)

    # Step 4: 拼装结构化决策题（共识对比项自动降级为 L0/L1 不再打扰人！）
    questions: list[DecisionQuestion] = []
    for item in active_lb:
        sl = contrast_by_item.get(item.item_id)
        if sl is not None and sl.converged and not sl.needs_human_decision:
            auto_defaults.append(TriageItem(
                item_id=item.item_id,
                topic=item.topic,
                tier='L0_AUTO_DEFAULT',
                reversibility='moderate',
                reason=sl.arbitration_reason,
                default_decision=sl.options[0].core_claim if sl.options else item.default_decision,
                anchor_ref=item.anchor_ref,
            ))
            continue

        if sl is not None and sl.options:
            opts = [
                {
                    'id': opt.option_id,
                    'label': opt.label,
                    'description': f'{opt.core_claim}（取舍：{opt.tradeoff}）',
                    'risk': opt.biggest_risk,
                    'recommended': opt.option_id == sl.recommended_option_id,
                    'value': f'{opt.label}：{opt.core_claim}',
                }
                for opt in sl.options
            ]
            questions.append(DecisionQuestion(
                question_id=item.item_id,
                title=item.topic,
                why_it_matters=item.reason,
                recommended_option_id=sl.recommended_option_id,
                options=opts,
                anchor_ref=item.anchor_ref,
                contrast_diffs=sl.core_diffs,
            ))
        else:
            rec_id = f'{item.item_id}-rec'
            alt_id = f'{item.item_id}-alt'
            rec_text = item.default_decision or '按系统推荐的最小改动安全边界推进'
            opts = [
                {
                    'id': rec_id,
                    'label': '采用推荐方案',
                    'description': rec_text,
                    'recommended': True,
                    'value': rec_text,
                },
                {
                    'id': alt_id,
                    'label': '收紧范围 / 先出最小验证版',
                    'description': f'针对「{item.topic}」先仅做隔离最小原型验证，确认后再扩全量。',
                    'recommended': False,
                    'value': f'先做「{item.topic}」最小隔离验证版',
                },
            ]
            questions.append(DecisionQuestion(
                question_id=item.item_id,
                title=item.topic,
                why_it_matters=item.reason,
                recommended_option_id=rec_id,
                options=opts,
                anchor_ref=item.anchor_ref,
            ))

    board_id = 'board-' + hashlib.sha256(
        f'{ticket_id}:{ticket_revision}:{round_index}:{goal_text}'.encode('utf-8')
    ).hexdigest()[:12]
    summary_line = (
        f'已自动查明 {len(facts)} 项背景 · {len(auto_defaults)} 项按默认推进 · '
        f'{len(assumption_log)} 项记入假设账本 · '
        + (f'仅剩 {len(questions)} 个关键决定（已预选推荐项）' if questions else '0 项待确认，可直接全自动开工')
    )
    return BatchedDecisionBoard(
        board_id=board_id,
        ticket_id=ticket_id,
        ticket_revision=ticket_revision,
        round_index=round_index,
        max_rounds=MAX_CONFIRMATION_ROUNDS,
        summary_line=summary_line,
        skeleton_preview=skeleton,
        auto_resolved_facts=facts,
        auto_defaults=auto_defaults,
        assumption_log=assumption_log,
        load_bearing_questions=questions,
        contrast_slices=contrast_slices,
        deferred_question_count=deferred_count,
    )


def apply_decision_board_answers(
    board: BatchedDecisionBoard | dict[str, Any],
    *,
    use_all_recommended: bool = False,
    selections: dict[str, str] | None = None,
    custom_notes: dict[str, str] | None = None,
) -> ConfirmedDecisionRecord:
    """将用户一次点选（或一键「全部按推荐开工」）冻结为标准澄清与授权回复。"""
    data = board.to_dict() if isinstance(board, BatchedDecisionBoard) else dict(board)
    questions = data.get('load_bearing_questions')
    validate_confirmation_limits(data.get('round_index'), data.get('max_rounds'), questions)
    if type(use_all_recommended) is not bool:
        raise ValueError('一键推荐参数无效')
    for mapping in (selections, custom_notes):
        if mapping is not None and (not isinstance(mapping, dict)
                                    or any(not isinstance(k, str) or not isinstance(v, str)
                                           for k, v in mapping.items())):
            raise ValueError('决策选项或补充说明格式无效')
    if any(not isinstance(q, dict) or not isinstance(q.get('question_id'), str)
           or not q['question_id'].strip() for q in questions):
        raise ValueError('确认问题编号无效')
    question_ids = {q['question_id'] for q in questions}
    if len(question_ids) != len(questions):
        raise ValueError('确认问题编号不可重复')
    chosen_map = selections or {}
    notes_map = {key: value.strip() for key, value in (custom_notes or {}).items() if value.strip()}
    if (set(chosen_map) | set(custom_notes or {})) - question_ids:
        raise ValueError('所选问题不属于当前决策板')
    if not use_all_recommended and set(chosen_map) != question_ids:
        raise ValueError('请完成本轮全部确认项')
    answers: dict[str, str] = {}
    lines: list[str] = []

    for q in questions:
        qid = str(q['question_id'])
        rows = q.get('options')
        if (not isinstance(rows, list) or not rows
                or any(not isinstance(opt, dict) or not isinstance(opt.get('id'), str)
                       or not opt['id'].strip() for opt in rows)):
            raise ValueError(f'问题 {qid} 的选项无效')
        options = {opt['id']: opt for opt in rows}
        rec_id = q.get('recommended_option_id')
        if len(options) != len(rows) or not isinstance(rec_id, str) or rec_id not in options:
            raise ValueError(f'问题 {qid} 的推荐选项无效')
        selected_id = rec_id if use_all_recommended else chosen_map[qid]
        if selected_id not in options or (use_all_recommended and chosen_map.get(qid, rec_id) != rec_id):
            raise ValueError(f'问题 {qid} 的选项无效')
        if qid in notes_map and q.get('allow_custom_note', True) is not True:
            raise ValueError(f'问题 {qid} 不接受补充说明')
        opt = options[selected_id]
        answers[qid] = selected_id
        note = notes_map.get(qid)
        val = str(opt.get('value') or opt.get('label') or selected_id)
        entry = f'- {q["title"]}：{val}'
        if note:
            entry += f'（补充：{note}）'
        lines.append(entry)

    assumptions = [
        f'{item["topic"]}：{item.get("default_decision") or item.get("reason")}'
        for item in (data.get('assumption_log') or [])
    ]
    if assumptions:
        lines.append('已确认执行期假设（交付 Diff 复核）：' + '；'.join(assumptions))

    return ConfirmedDecisionRecord(
        board_id=str(data['board_id']),
        ticket_id=str(data['ticket_id']),
        ticket_revision=int(data['ticket_revision']),
        used_all_recommended=bool(use_all_recommended),
        answers=answers,
        custom_notes=notes_map,
        accepted_assumptions=assumptions,
        formatted_clarification_text='\n'.join(lines) if lines else '全部确认项已按系统默认方案放行。',
    )


def project_decision_board_for_feishu(board: BatchedDecisionBoard | dict[str, Any]) -> dict[str, Any]:
    """飞书只提示回到原单，工单材料、决策选项和会话能力留在工作台。"""
    return {'summary_lines': ['请回工作台查看本机决策板，核对答复与模型接收方后提交。']}
