"""在工单授权边界内侦察本机资料，只汇总明确获准的公开样本。"""
from __future__ import annotations

from itertools import islice
import os
from pathlib import Path
import stat
from typing import Any

from .schemas import ReconFact

from superagent.local_references import MAX_SCAN_ENTRIES

from .workspace_access import checked_path, is_sensitive_component, open_checked_descriptor, safe_text_preview


def _repo_entries(root: Path) -> list[str]:
    try:
        with open_checked_descriptor(root, directory=True) as fd, os.scandir(fd) as entries:
            names = []
            for entry in islice(entries, MAX_SCAN_ENTRIES):
                if is_sensitive_component(entry.name):
                    continue
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                    names.append(entry.name)
            return sorted(names)[:8]
    except OSError:
        return []


def _reference_name(row: Any) -> str:
    if not isinstance(row, dict):
        return ''
    paths = [row[key] for key in ('name', 'relative_path', 'path') if key in row]
    if not paths:
        return ''
    for raw in paths:
        if not isinstance(raw, str) or not raw.strip() or '\x00' in raw or '\\' in raw:
            return ''
        path = Path(raw)
        if not path.name or '..' in path.parts or any(is_sensitive_component(part) for part in path.parts):
            return ''
        if path.is_absolute() and checked_path(path) is None:
            return ''
    return Path(paths[0]).name


def _approved_public_sample(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.get('visibility') == 'public'
        and value.get('allow_recon_summary') is True
        and not any(value.get(key) for key in ('blind_review', 'blind_history', 'blind_status'))
    )


def run_silent_recon(
    *,
    goal_text: str,
    repo_root: str | Path | None = None,
    local_references: list[dict[str, Any]] | None = None,
    recent_tickets: list[dict[str, Any]] | None = None,
    team_stats: dict[str, Any] | None = None,
    blind_mode: bool = False,
) -> list[ReconFact]:
    """在授权只读范围内静默提取已查明的背景事实（全部附带出处）。"""
    if type(blind_mode) is not bool:
        raise ValueError('盲评开关参数无效')
    if blind_mode:
        return []

    facts: list[ReconFact] = []
    goal_low = str(goal_text or '').lower()

    # 1. 扫描授权仓库目录与 AGENTS.md 约束
    root_path = checked_path(Path(repo_root).expanduser()) if repo_root else None
    if root_path is not None and root_path.is_dir():
        top_entries = _repo_entries(root_path)
        if top_entries:
            facts.append(ReconFact(
                fact_id='recon-repo-layout',
                category='repo_structure',
                summary=f'已识别工作区顶层模块：{", ".join(top_entries)}',
                source=str(root_path.name) + '/',
                confidence='high',
            ))
        excerpt = safe_text_preview(root_path / 'AGENTS.md', 3600) or ''
        rules: list[str] = []
        if '日常中文' in excerpt:
            rules.append('日常中文汇报（先结论后细节）')
        if '集中审计' in excerpt or '推送到 GitHub 前' in excerpt:
            rules.append('推送前仅跑本地回归与隐私检查，推后由 Codex 集中审计')
        if '独立分支' in excerpt:
            rules.append('独立可回退小分支提交')
        if rules:
            facts.append(ReconFact(
                fact_id='recon-agents-md',
                category='policy_rule',
                summary='已继承项目红线：' + '；'.join(rules),
                source='AGENTS.md',
                confidence='high',
            ))

    # 2. 整理只读参考的安全文件名，避免披露本机绝对路径
    refs = list(local_references or [])
    names = [name for item in refs[:6] if (name := _reference_name(item))]
    if names:
        facts.append(ReconFact(
            fact_id='recon-local-refs',
            category='local_ref',
            summary=f'识别 {len(names)} 项本机只读参考（原件留本机）：' + '、'.join(names[:4]),
            source='local_references',
            confidence='high',
        ))

    # 只统计获准的公开、已结束样本，不转述评语、标签或候选内容。
    if isinstance(recent_tickets, list):
        closed_count = sum(
            _approved_public_sample(row) and row.get('status') in ('completed', 'COMPLETED')
            for row in recent_tickets[:20]
        )
        if closed_count:
            facts.append(ReconFact(
                fact_id='recon-history-prefs',
                category='history_preference',
                summary=f'有 {closed_count} 条已完结的公开历史工单获准用于汇总。',
                source='recent_tickets',
                confidence='high',
            ))
    combos = team_stats.get('combos') if isinstance(team_stats, dict) else None
    if isinstance(combos, list):
        combo_count = sum(_approved_public_sample(row) for row in combos[:20])
        if combo_count:
            facts.append(ReconFact(
                fact_id='recon-team-stats',
                category='stats',
                summary=f'有 {combo_count} 个公开小队组合获准用于汇总。',
                source='team_stats',
                confidence='high',
            ))

    # 5. 依据目标语义补充前端/双端/GitHub 已知上下文
    if any(k in goal_low for k in ('飞书', 'feishu', '双端', '手机')):
        facts.append(ReconFact(
            fact_id='recon-dual-channel',
            category='repo_structure',
            summary='已识别双端入口：桌面单壳工作台（网页工作台/frontend）+ 飞书点选卡片（飞书工作入口/click_cards.py）',
            source='outer_channels.py',
            confidence='high',
        ))

    return facts
