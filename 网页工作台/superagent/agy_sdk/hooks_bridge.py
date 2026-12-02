"""AGY SDK 生命周期钩子桥接器：实时 SSE 进度流、单分支 L2 暂停与看门狗停止门禁。"""
from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any, Awaitable, Callable


@dataclass
class BranchTelemetry:
    agent_id: str
    package_id: str
    status: str = 'idle'  # idle | running | awaiting_l2 | completed | failed
    started_monotonic: float = 0.0
    finished_monotonic: float = 0.0
    tool_calls: int = 0
    tool_errors: int = 0
    latest_event: str = ''
    pending_l2_prompt: dict[str, Any] | None = None
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def elapsed_ms(self) -> int:
        if not self.started_monotonic:
            return 0
        return max(0, int(((self.finished_monotonic or time.monotonic()) - self.started_monotonic) * 1000))

    def snapshot(self) -> dict[str, Any]:
        return {
            'agent_id': self.agent_id,
            'package_id': self.package_id,
            'status': self.status,
            'elapsed_ms': self.elapsed_ms,
            'tool_calls': self.tool_calls,
            'tool_errors': self.tool_errors,
            'latest_event': self.latest_event,
            'pending_l2_prompt': self.pending_l2_prompt,
        }


class SuperAgentHooksBridge:
    """将 AGY SDK hooks 事件接入 Autoloop SSE 进度流与单分支非阻塞暂停机制。"""

    def __init__(
        self,
        *,
        ticket_id: str,
        emit_event: Callable[[dict[str, Any]], None] | None = None,
        interaction_resolver: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]] | None = None,
        max_consecutive_errors: int = 3,
    ) -> None:
        self.ticket_id = ticket_id
        self._emit = emit_event or (lambda _evt: None)
        self._interaction_resolver = interaction_resolver
        self.max_consecutive_errors = max_consecutive_errors
        self.branches: dict[str, BranchTelemetry] = {}
        self.event_log: list[dict[str, Any]] = []

    def branch(self, package_id: str, agent_id: str = 'capability_worker') -> BranchTelemetry:
        if package_id not in self.branches:
            self.branches[package_id] = BranchTelemetry(agent_id=agent_id, package_id=package_id)
        return self.branches[package_id]

    def record(self, package_id: str, agent_id: str, kind: str, message: str, **extra: Any) -> dict[str, Any]:
        b = self.branch(package_id, agent_id)
        if not b.started_monotonic:
            b.started_monotonic = time.monotonic()
        b.latest_event = message
        event = {
            'ticket_id': self.ticket_id,
            'package_id': package_id,
            'agent_id': agent_id,
            'kind': kind,
            'message': message,
            'elapsed_ms': b.elapsed_ms,
            **extra,
        }
        b.events.append(event)
        self.event_log.append(event)
        self._emit(event)
        return event

    def live_summary(self) -> dict[str, Any]:
        return {
            'ticket_id': self.ticket_id,
            'active_branches': [b.snapshot() for b in self.branches.values() if b.status in ('running', 'awaiting_l2')],
            'all_branches': [b.snapshot() for b in self.branches.values()],
            'paused_branches': [b.package_id for b in self.branches.values() if b.status == 'awaiting_l2'],
            'total_events': len(self.event_log),
        }

    def build_sdk_hooks(self, *, package_id: str, agent_id: str, require_evidence_summary: bool = False) -> list[Any]:
        """构造真实的 google.antigravity.hooks 钩子列表，绑定到单分支遥测。"""
        from google.antigravity import types
        from google.antigravity.hooks import hooks

        bridge = self
        consecutive_errors = {'count': 0}

        @hooks.on_session_start
        async def _on_start() -> None:
            b = bridge.branch(package_id, agent_id)
            b.status = 'running'
            b.started_monotonic = time.monotonic()
            b.finished_monotonic = 0.0
            b.pending_l2_prompt = None
            b.tool_calls = 0
            b.tool_errors = 0
            consecutive_errors['count'] = 0
            bridge.record(package_id, agent_id, 'session_start', f'{agent_id} 启动分支 {package_id}')

        @hooks.pre_tool_call_decide
        async def _before_tool(_data: Any) -> Any:
            if bridge.branch(package_id, agent_id).status == 'failed':
                return types.HookResult(allow=False, message='本分支已触发停止门禁。')
            return types.HookResult(allow=True)

        @hooks.post_tool_call
        async def _post_tool(data: Any) -> None:
            b = bridge.branch(package_id, agent_id)
            b.tool_calls += 1
            if data.error or data.exception:
                return
            consecutive_errors['count'] = 0
            tool_name = data.name.value if isinstance(data.name, types.BuiltinTools) else data.name
            bridge.record(package_id, agent_id, 'tool_done', f'完成工具调用 {tool_name}', tool_calls=b.tool_calls)

        @hooks.on_tool_error
        async def _on_error(data: Exception) -> None:
            b = bridge.branch(package_id, agent_id)
            b.tool_errors += 1
            consecutive_errors['count'] += 1
            bridge.record(
                package_id,
                agent_id,
                'tool_error',
                f'工具报错（连续 {consecutive_errors["count"]} 次）',
                consecutive_errors=consecutive_errors['count'],
            )
            if consecutive_errors['count'] >= bridge.max_consecutive_errors:
                b.status = 'failed'
                b.finished_monotonic = time.monotonic()
                bridge.record(package_id, agent_id, 'watchdog_stop', '连续工具错误达到上限，本分支停止。')
            return '工具执行失败，请核对输入和授权。'

        @hooks.on_interaction
        async def _on_interact(data: Any) -> Any:
            b = bridge.branch(package_id, agent_id)
            if b.status == 'failed':
                return types.QuestionHookResult(responses=[], cancelled=True)
            b.status = 'awaiting_l2'
            b.finished_monotonic = time.monotonic()
            prompt_payload = {
                'questions': [question.model_dump(mode='json') for question in data.questions[:4]],
                'package_id': package_id,
            }
            b.pending_l2_prompt = prompt_payload
            bridge.record(package_id, agent_id, 'branch_l2_pause', f'分支 {package_id} 正等待确认')
            try:
                if bridge._interaction_resolver is None:
                    return types.QuestionHookResult(responses=[], cancelled=True)
                resolved = await bridge._interaction_resolver(package_id, prompt_payload)
                return types.QuestionHookResult.model_validate(resolved)
            finally:
                b.status = 'running'
                b.finished_monotonic = 0.0
                b.pending_l2_prompt = None

        @hooks.stop
        async def _on_stop(data: Any) -> Any:
            b = bridge.branch(package_id, agent_id)
            if b.status == 'failed' or data.error_message or data.stop_reason != types.StopReason.UNSPECIFIED:
                b.status = 'failed'
                b.finished_monotonic = b.finished_monotonic or time.monotonic()
                bridge.record(package_id, agent_id, 'stop_gate', '本分支已停止，未确认验收。')
            elif require_evidence_summary and len(data.response_text.strip()) < 20:
                if data.continuation_count == 0:
                    return types.StopHookResult(
                        decision=types.StopDecision.CONTINUE,
                        reason='结束前请补充可核验的检查位置与结果摘要。',
                    )
                b.status = 'failed'
                b.finished_monotonic = time.monotonic()
                bridge.record(package_id, agent_id, 'evidence_missing', '缺少检查摘要，未确认验收。')
            return types.StopHookResult(decision=types.StopDecision.ALLOW_STOP)

        @hooks.on_session_end
        async def _on_end() -> None:
            b = bridge.branch(package_id, agent_id)
            if b.status == 'running':
                b.status = 'completed'
            b.finished_monotonic = b.finished_monotonic or time.monotonic()
            bridge.record(package_id, agent_id, 'session_end', f'{agent_id} 结束分支 {package_id}')

        return [_on_start, _before_tool, _post_tool, _on_error, _on_interact, _on_stop, _on_end]
