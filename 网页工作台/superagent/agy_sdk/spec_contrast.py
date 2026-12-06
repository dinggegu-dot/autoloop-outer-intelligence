"""20 秒并发决策断面对比（Spec-Slice Contrast）与分歧裁判器。

取代旧版「负责人写完整初稿 → 顾问审稿 → 执行者重写」的串行双写瀑布流：
1. 仅针对承重墙级的关键分叉，用 asyncio.gather 真正并发启动 Builder（务实落地派）
   与 Challenger（高上限挑战派），两者各自严格限字 <= 400 字；
2. 分歧裁判器（arbitrate_contrast）自动识别共识 vs 客观违规 vs 真价值取舍：
   - 共识：把挑战派的避坑点融合进主方案，needs_human_decision=False（0 打扰直走）；
   - 真分歧：提炼最多 3 条核心差异（core_diffs），直接嵌入批量决策板供 1 次点选。
"""
from __future__ import annotations

import asyncio
import hashlib
from tempfile import TemporaryDirectory
import time
from typing import Any, Awaitable, Callable

from .schemas import ContrastOption, SpecContrastSlice

ContrastRunner = Callable[[str, str, dict[str, Any]], Awaitable[ContrastOption]]
LIVE_CONTRAST_BACKENDS = ('agy_cli', 'agy_sdk', 'codex_cli', 'unified_driver')
CONTRAST_BACKENDS = ('deterministic', 'auto', *LIVE_CONTRAST_BACKENDS)


def validate_timeout_seconds(seconds: float, *, maximum: float) -> float:
    if type(seconds) not in (int, float) or not 0 < seconds <= maximum:
        raise ValueError(f'超时参数必须是大于 0 且不超过 {maximum:g} 秒的数值')
    return float(seconds)


def _token_set(text: str) -> set[str]:
    clean = ''.join(ch.lower() if (ch.isalnum() or '\u4e00' <= ch <= '\u9fff') else ' ' for ch in text)
    tokens: set[str] = set()
    for chunk in clean.split():
        if len(chunk) <= 4:
            tokens.add(chunk)
        else:
            for i in range(len(chunk) - 1):
                tokens.add(chunk[i:i + 2])
    return tokens


def _semantic_overlap(left: str, right: str) -> float:
    a, b = _token_set(left), _token_set(right)
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _default_builder_option(topic: str, context: dict[str, Any]) -> ContrastOption:
    return ContrastOption(
        option_id='opt-builder',
        stance='builder',
        label='务实低风险路线（推荐）',
        core_claim=f'围绕「{topic}」复用现有 SQLite 账本与统一 ES Module 架构，增量扩展独立模块，保持零回归风险并快速交付。',
        tradeoff='优先稳定性、交付速度与可回退性；暂不引入重型外部中间件。',
        biggest_risk='若后续规模增长 10 倍，需要二次抽离存储层。',
        mini_spec='复用现有契约 + 新增隔离模块 + 完整本地回归单测。',
        recommended=True,
    )


def _default_challenger_option(topic: str, context: dict[str, Any]) -> ContrastOption:
    return ContrastOption(
        option_id='opt-challenger',
        stance='challenger',
        label='高上限扩展路线',
        core_claim=f'围绕「{topic}」单独抽象插件化扩展引擎与独立状态视图，为未来多模型、多端并发预留更高上限。',
        tradeoff='长期扩展性更强，但本期新增模块和联调测试面更大。',
        biggest_risk='初期改动面较广，需要更严格的边界测试防止旧入口退化。',
        mini_spec='独立抽象接口层 + 适配器注册表 + 迁移兼容层。',
        recommended=False,
    )


async def _run_sdk_contrast_stance(
    stance: str,
    topic: str,
    context: dict[str, Any],
    *,
    model: str | None = None,
    api_key: str | None = None,
) -> ContrastOption:
    """当安装了 google-antigravity SDK 且鉴权就绪时，调用真实 AGY Agent 产出结构化断面。"""
    from google.antigravity import Agent, LocalAgentConfig, types

    from .policies import build_sdk_budget, build_sdk_policies
    from .schemas import get_pydantic_schemas

    started = time.monotonic()
    schemas = get_pydantic_schemas()
    response_schema = schemas.get('ContrastOptionModel')
    persona = (
        '你是务实落地架构师（Builder）。针对关键决策断面给出改动最小、零回归风险、交付最快的方案。'
        if stance == 'builder' else
        '你是独立高上限挑战架构师（Challenger）。不附和默认做法，指出潜在暗坑并提出更具扩展性或体验上限的替代路线及具体反例。'
    )
    config_kwargs: dict[str, Any] = {
        'system_instructions': (
            f'{persona}\n严格遵守：禁止编写完整实现代码，仅输出不超过 400 字的结构化决策断面。'
        ),
        'capabilities': types.CapabilitiesConfig(
            enable_subagents=False,
            enabled_tools=[types.BuiltinTools.FINISH],
            agent_behavior=types.AgentBehavior.AUTONOMOUS,
        ),
        'policies': build_sdk_policies(role='spec_contrast', workspaces=[]),
        'budget_config': build_sdk_budget('spec_contrast'),
        'response_schema': response_schema,
    }
    if model:
        config_kwargs['model'] = model
    if api_key:
        config_kwargs['api_key'] = api_key

    prompt = (
        f'决策断面主题：{topic}\n'
        f'工单目标：{context.get("goal_text", "")}\n'
        f'约束条件：{context.get("constraints", "")}\n'
        f'请以 stance="{stance}" 输出唯一一份结构化决策断面。'
    )
    # SDK 默认会把当前目录作为工作区。断面对比只使用显式输入。
    with TemporaryDirectory(prefix='agy-contrast-') as empty_workspace:
        config = LocalAgentConfig(workspaces=[empty_workspace], **config_kwargs)
        async with Agent(config=config) as agent:
            response = await agent.chat(prompt)
            data = await response.structured_output()
    elapsed_ms = max(1, int((time.monotonic() - started) * 1000))
    if not isinstance(data, dict):
        fallback = _default_builder_option(topic, context) if stance == 'builder' else _default_challenger_option(topic, context)
        fallback.elapsed_ms = elapsed_ms
        return fallback
    return ContrastOption(
        option_id=f'opt-{stance}',
        stance=stance,
        label=data.get('label') or ('务实落地路线' if stance == 'builder' else '高上限挑战路线'),
        core_claim=data.get('core_claim') or topic,
        tradeoff=data.get('tradeoff') or '待核对成本与取舍',
        biggest_risk=data.get('biggest_risk') or '待核对主要风险',
        mini_spec=data.get('mini_spec') or '',
        recommended=(stance == 'builder'),
        elapsed_ms=elapsed_ms,
    )


def arbitrate_contrast(
    topic: str,
    builder: ContrastOption,
    challenger: ContrastOption,
    *,
    wall_clock_ms: int = 0,
    serial_equivalent_ms: int = 0,
    force_human_if_divergent: bool = True,
) -> SpecContrastSlice:
    """分歧裁判器：区分实质共识（自动合并直走）与真价值取舍（提炼 <= 3 条核心差异交人拍板）。"""
    slice_id = 'contrast-' + hashlib.sha256(topic.encode('utf-8')).hexdigest()[:10]
    overlap = _semantic_overlap(builder.core_claim, challenger.core_claim)
    same_direction = overlap >= 0.52

    if same_direction:
        guardrails = [
            f'吸收挑战派风险提示：{challenger.biggest_risk}',
        ]
        if challenger.mini_spec and challenger.mini_spec != builder.mini_spec:
            guardrails.append(f'采纳补充边界：{challenger.mini_spec[:120]}')
        builder.recommended = True
        challenger.recommended = False
        return SpecContrastSlice(
            slice_id=slice_id,
            topic=topic,
            converged=True,
            needs_human_decision=False,
            recommended_option_id=builder.option_id,
            arbitration_reason='正反双方核心路线达成共识，已自动融合挑战派避坑点并直接放行（0 打扰）。',
            core_diffs=[],
            merged_guardrails=guardrails,
            options=[builder, challenger],
            wall_clock_ms=wall_clock_ms,
            serial_equivalent_ms=serial_equivalent_ms or (builder.elapsed_ms + challenger.elapsed_ms),
        )

    builder.recommended = True
    challenger.recommended = False
    core_diffs = [
        f'路线差异：{builder.label}主打「{builder.core_claim[:46]}」 vs {challenger.label}主打「{challenger.core_claim[:46]}」',
        f'成本取舍：{builder.tradeoff[:64]} vs {challenger.tradeoff[:64]}',
        f'主要风险：{builder.biggest_risk[:64]} vs {challenger.biggest_risk[:64]}',
    ]
    return SpecContrastSlice(
        slice_id=slice_id,
        topic=topic,
        converged=False,
        needs_human_decision=force_human_if_divergent,
        recommended_option_id=builder.option_id,
        arbitration_reason='双方存在实质架构/体验取舍，已提炼 3 条核心差异并挂入决策板供一键拍板。',
        core_diffs=core_diffs,
        merged_guardrails=[f'若选默认路线，需同步防范：{builder.biggest_risk}'],
        options=[builder, challenger],
        wall_clock_ms=wall_clock_ms,
        serial_equivalent_ms=serial_equivalent_ms or (builder.elapsed_ms + challenger.elapsed_ms),
    )


async def _run_driver_contrast_stance(
    stance: str,
    topic: str,
    context: dict[str, Any],
    *,
    runtime: str,
    model: str | None = None,
    effort: str | None = None,
    timeout_seconds: float = 60.0,
) -> ContrastOption:
    """通过统一双 CLI 驱动（Codex CLI 或 AGY CLI，免 API Key）运行结构化决策断面对比。"""
    from pathlib import Path
    from superagent.drivers.base import AGY_RUNTIME, CODEX_RUNTIME, DriverRequest, MODE_STRUCTURED_ONLY
    from superagent.drivers.registry import get_driver
    from .cli_backend import CONTRAST_OPTION_JSON_SCHEMA

    started = time.monotonic()
    driver = get_driver(runtime)
    chosen_model = model or ('gemini-4-neon' if runtime == AGY_RUNTIME else 'gpt-6.2-sol')
    chosen_effort = effort or ('low' if stance == 'builder' else 'medium')
    persona = (
        '你是务实落地架构师（Builder）。针对关键决策断面给出改动最小、零回归风险、交付最快的方案。'
        if stance == 'builder' else
        '你是独立高上限挑战架构师（Challenger）。不附和默认做法，指出潜在暗坑并提出更具扩展性或体验上限的替代路线及具体反例。'
    )
    prompt = (
        f'{persona}\n严格遵守：禁止编写完整实现代码，仅输出不超过 400 字的结构化决策断面。\n'
        f'决策断面主题：{topic}\n'
        f'工单目标：{context.get("goal_text", "")}\n'
        f'约束条件：{context.get("constraints", "")}\n'
        f'请以 option_id="opt-{stance}" 输出唯一一份 JSON 决策断面。'
    )

    def _blocking() -> dict[str, Any]:
        with TemporaryDirectory(prefix='autoloop-contrast-drv-') as tmp:
            req = DriverRequest(
                role=f'spec_contrast_{stance}',
                mode=MODE_STRUCTURED_ONLY,
                model=chosen_model,
                effort=chosen_effort,
                prompt=prompt,
                schema=CONTRAST_OPTION_JSON_SCHEMA,
                workspace=None,
                output_dir=Path(tmp),
                deadline=time.monotonic() + timeout_seconds,
            )
            return driver.invoke(req)

    receipt = await asyncio.to_thread(_blocking)
    data = receipt.get('result') or {}
    elapsed_ms = max(1, int((time.monotonic() - started) * 1000))
    return ContrastOption(
        option_id=f'opt-{stance}',
        stance=stance,
        label=str(data.get('label') or ('务实落地路线' if stance == 'builder' else '高上限挑战路线'))[:60],
        core_claim=str(data.get('core_claim') or topic)[:300],
        tradeoff=str(data.get('tradeoff') or '待核对成本与取舍')[:240],
        biggest_risk=str(data.get('biggest_risk') or '待核对主要风险')[:240],
        mini_spec=str(data.get('mini_spec') or '')[:400],
        recommended=(stance == 'builder'),
        elapsed_ms=elapsed_ms,
    )


async def run_parallel_spec_contrast(
    topic: str,
    context: dict[str, Any],
    *,
    runner: ContrastRunner | None = None,
    use_live_sdk: bool = False,
    backend: str = 'deterministic',  # deterministic | agy_cli | agy_sdk | codex_cli | unified_driver | auto
    cli_backend: Any = None,
    driver_runtime: str | None = None,
    stance_runtimes: dict[str, str] | None = None,
    effort: str | None = None,
    allow_model_input: bool = False,
    timeout_seconds: float | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> SpecContrastSlice:
    """使用 asyncio.gather 真并发运行 Builder 与 Challenger，并用裁判器收口。

    支持：
    - unified_driver / codex_cli：免 API Key，走统一 RuntimeDriver（支持 Codex CLI 与 AGY CLI 任意搭配甚至跨软件互审）；
    - agy_cli：免 API Key，并发拉起两个隔离的本机 `agy` CLI 子进程（需显式 allow_model_input=True）；
    - agy_sdk：兼容旧测试分支；
    - deterministic：离线确定性回退（默认）。
    """
    if type(use_live_sdk) is not bool or type(backend) is not str or backend not in CONTRAST_BACKENDS:
        raise ValueError('在线决策断面对比参数无效')
    if (use_live_sdk or backend in LIVE_CONTRAST_BACKENDS) and allow_model_input is not True:
        raise ValueError('在线决策断面对比需要本次模型输入授权')
    if timeout_seconds is not None:
        timeout_seconds = validate_timeout_seconds(timeout_seconds, maximum=120.0)

    effective_backend = 'deterministic' if backend == 'auto' else backend
    if use_live_sdk and effective_backend == 'deterministic':
        effective_backend = 'agy_sdk'

    active_cli = cli_backend
    if effective_backend == 'agy_cli' and active_cli is None and runner is None:
        from .cli_backend import AgyCliBackend
        active_cli = AgyCliBackend()

    started = time.monotonic()
    effective_timeout = timeout_seconds if timeout_seconds is not None else (
        90.0 if effective_backend in ('agy_cli', 'codex_cli', 'unified_driver') and runner is None else 20.0
    )

    async def _invoke(stance: str) -> ContrastOption:
        t0 = time.monotonic()
        if runner is not None:
            opt = await runner(stance, topic, context)
            if not opt.elapsed_ms:
                opt.elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
            return opt
        if effective_backend in ('codex_cli', 'unified_driver'):
            from superagent.drivers.base import AGY_RUNTIME, CODEX_RUNTIME
            rt = (stance_runtimes or {}).get(stance) or driver_runtime or (
                CODEX_RUNTIME if effective_backend == 'codex_cli' else AGY_RUNTIME
            )
            return await _run_driver_contrast_stance(
                stance, topic, context, runtime=rt, model=model, effort=effort, timeout_seconds=effective_timeout,
            )
        if effective_backend == 'agy_cli' and active_cli is not None:
            return await active_cli.run_contrast_stance(
                stance, topic, context, allow_model_input=True, model=model, timeout_seconds=effective_timeout,
            )
        if effective_backend == 'agy_sdk':
            return await _run_sdk_contrast_stance(stance, topic, context, model=model, api_key=api_key)
        opt = _default_builder_option(topic, context) if stance == 'builder' else _default_challenger_option(topic, context)
        opt.elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
        return opt

    tasks = [asyncio.create_task(_invoke(stance)) for stance in ('builder', 'challenger')]
    try:
        builder, challenger = await asyncio.wait_for(asyncio.gather(*tasks), timeout=effective_timeout)
    except (TimeoutError, asyncio.TimeoutError):
        raise ValueError('在线决策断面对比超时，请稍后重试') from None
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    wall_ms = max(1, int((time.monotonic() - started) * 1000))
    serial_ms = builder.elapsed_ms + challenger.elapsed_ms
    return arbitrate_contrast(
        topic,
        builder,
        challenger,
        wall_clock_ms=wall_ms,
        serial_equivalent_ms=serial_ms,
    )
