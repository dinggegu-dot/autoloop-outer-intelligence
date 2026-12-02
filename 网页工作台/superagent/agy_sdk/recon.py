"""静默上下文侦察引擎（五步确认漏斗 · 第 1 步）。

在向用户弹出任何确认题之前，先在当次授权的只读边界内静默扫描：
1. 仓库根目录结构与 AGENTS.md 长期约定；
2. 建单附带的本机只读参考文件（复用 local_references 安全边界，拦截密钥与敏感路径）；
3. 近期历史工单的退回批注与成功偏好；
4. 近 30 天小队复盘数据（team_stats）里的模型胜率与平均耗时。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .schemas import ReconFact

try:
    from superagent.local_references import _is_blocked_path, _is_sensitive_name
except Exception:  # pragma: no cover - 独立模块导入兜底
    def _is_sensitive_name(name: str) -> bool:
        low = name.lower()
        return any(tok in low for tok in ('.env', 'secret', 'private.json', 'master.key', '.pem', '.key', '.db'))

    def _is_blocked_path(_path: Path, _root: Path, _home: Path) -> bool:
        return False


_EXTRA_SENSITIVE_NAMES = frozenset({
    'private.json', 'settings.json', 'config.local.json', 'master.key', 'secrets.env',
})


def _is_recon_sensitive(name: str) -> bool:
    low = str(name or '').lower()
    return low in _EXTRA_SENSITIVE_NAMES or _is_sensitive_name(name)


def _safe_read_excerpt(path: Path, *, max_bytes: int = 4000) -> str:
    if not path.is_file() or path.is_symlink() or _is_recon_sensitive(path.name):
        return ''
    try:
        raw = path.read_bytes()[:max_bytes]
    except OSError:
        return ''
    if b'\0' in raw:
        return ''
    return raw.decode('utf-8', errors='replace')


def run_silent_recon(
    *,
    goal_text: str,
    repo_root: str | Path | None = None,
    local_references: list[dict[str, Any]] | None = None,
    recent_tickets: list[dict[str, Any]] | None = None,
    team_stats: dict[str, Any] | None = None,
) -> list[ReconFact]:
    """在授权只读范围内静默提取已查明的背景事实（全部附带出处）。"""
    facts: list[ReconFact] = []
    home = Path.home().resolve()
    goal_low = str(goal_text or '').lower()

    # 1. 扫描授权仓库目录与 AGENTS.md 约束
    if repo_root:
        root_path = Path(repo_root).expanduser().resolve()
        if root_path.is_dir() and not _is_blocked_path(root_path, root_path, home):
            top_entries = sorted(
                p.name for p in root_path.iterdir()
                if not p.name.startswith('.')
                and not _is_recon_sensitive(p.name)
                and not _is_blocked_path(p, root_path, home)
            )[:12]
            if top_entries:
                facts.append(ReconFact(
                    fact_id='recon-repo-layout',
                    category='repo_structure',
                    summary=f'已识别工作区顶层模块：{", ".join(top_entries[:8])}',
                    source=str(root_path.name) + '/',
                    confidence='high',
                ))
            for candidate in (root_path / 'AGENTS.md', root_path.parent / 'AGENTS.md'):
                if candidate.is_file() and not _is_blocked_path(candidate, candidate.parent, home):
                    excerpt = _safe_read_excerpt(candidate, max_bytes=3600)
                    if excerpt:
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
                    break

    # 2. 整理建单已显式授权的本机只读参考文件
    refs = list(local_references or [])
    if refs:
        names = [str(item.get('name') or item.get('relative_path') or item.get('path') or '').strip()
                 for item in refs[:6]]
        names = [n for n in names if n and not _is_recon_sensitive(Path(n).name)]
        if names:
            facts.append(ReconFact(
                fact_id='recon-local-refs',
                category='local_ref',
                summary=f'已挂载 {len(refs)} 项本机只读参考（原件留本机）：' + '、'.join(names[:4]),
                source='local_references',
                confidence='high',
            ))

    # 3. 检索近期同类历史工单与用户退回习惯
    tickets = list(recent_tickets or [])
    matched_notes: list[str] = []
    for row in tickets[:20]:
        if not isinstance(row, dict):
            continue
        returns = row.get('return_notes') or row.get('review_feedback') or []
        if isinstance(returns, str) and returns.strip():
            returns = [returns.strip()]
        for note in returns:
            text = str(note or '').strip()
            if text and text not in matched_notes:
                matched_notes.append(text[:120])
        if len(matched_notes) >= 3:
            break
    if matched_notes:
        facts.append(ReconFact(
            fact_id='recon-history-prefs',
            category='history_preference',
            summary='已继承历史退回偏好：' + '；'.join(matched_notes[:2]),
            source='recent_tickets',
            confidence='medium',
        ))

    # 4. 读取近 30 天小队复盘数据指导自动路由
    combos = (team_stats or {}).get('combos') or []
    if combos:
        ranked = sorted(
            combos,
            key=lambda item: (
                float(item.get('first_pass_rate') or 0.0),
                -float(item.get('avg_duration_seconds') or 9999.0),
            ),
            reverse=True,
        )
        best = ranked[0]
        label = str(best.get('label') or best.get('combo') or '默认小队')
        rate = int(round(float(best.get('first_pass_rate') or 0.0) * 100))
        avg_s = int(round(float(best.get('avg_duration_seconds') or 0.0)))
        facts.append(ReconFact(
            fact_id='recon-team-stats',
            category='stats',
            summary=f'近 30 天最优组合「{label}」（一次通过率 {rate}% · 平均耗时 {avg_s}s），已设为默认推荐路由',
            source='team_stats(30d)',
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
