"""本机共享多软件协同账本（0600 严格私有 SQLite）。

承载四大跨软件通用状态（无损向后兼容 v2.0 已有账本记录）：
1. exchanges：跨端审计 / 优化 / 多轮追问（peer_reply 链路 parent_exchange_id & round_index）/ 多端会诊（peer_panel）/ 隔离试改；
2. project_pins：跨所有软件置顶共享的硬约束、关键架构决定与当前里程碑（永不被聊天滑窗挤丢）；
3. inbox_messages：定向或广播（*）的异步交接信箱（按 runtime 独立记录已读状态）；
4. workspace_links：跨平行/兄弟目录的逻辑项目组绑定（解决不同软件打开同一项目的不同关联目录时失联的问题）。
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
import time
from typing import Any, Callable, Iterable
import uuid


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS exchanges (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    created_iso TEXT NOT NULL,
    workspace TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_runtime TEXT NOT NULL,
    target_runtime TEXT NOT NULL,
    target_model TEXT NOT NULL DEFAULT '',
    target_session_id TEXT NOT NULL DEFAULT '',
    sandbox_mode TEXT NOT NULL DEFAULT 'read-only',
    task TEXT NOT NULL,
    dissatisfaction TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    response_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '[]',
    worktree_path TEXT NOT NULL DEFAULT '',
    worktree_digest TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok',
    parent_exchange_id TEXT NOT NULL DEFAULT '',
    round_index INTEGER NOT NULL DEFAULT 1,
    resumed_from_session TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_exchanges_ws_time ON exchanges(workspace, created_at DESC);

CREATE TABLE IF NOT EXISTS project_pins (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    created_iso TEXT NOT NULL,
    workspace TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'decision',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    author_runtime TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_pins_ws_active ON project_pins(workspace, active, created_at DESC);

CREATE TABLE IF NOT EXISTS inbox_messages (
    id TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    created_iso TEXT NOT NULL,
    workspace TEXT NOT NULL,
    from_runtime TEXT NOT NULL,
    to_runtime TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    related_exchange_id TEXT NOT NULL DEFAULT '',
    read_by_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_inbox_ws_time ON inbox_messages(workspace, created_at DESC);

CREATE TABLE IF NOT EXISTS workspace_links (
    ws_a TEXT NOT NULL,
    ws_b TEXT NOT NULL,
    created_at REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (ws_a, ws_b)
);
"""

_EXCHANGE_MIGRATIONS: tuple[tuple[str, str], ...] = (
    ("parent_exchange_id", "TEXT NOT NULL DEFAULT ''"),
    ("round_index", "INTEGER NOT NULL DEFAULT 1"),
    ("resumed_from_session", "TEXT NOT NULL DEFAULT ''"),
)

VALID_PIN_CATEGORIES = ("constraint", "decision", "milestone", "note")


def _iso_now(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")


def _ws_matches_group(record_ws_raw: str, group: tuple[Path, ...]) -> bool:
    """宽松目录匹配（仅用于近邻历史展示/会话发现，不用于写权限或跨项目 ID 授权）。"""
    try:
        rec_ws = Path(record_ws_raw).resolve()
    except OSError:
        return False
    for ws in group:
        if rec_ws == ws or rec_ws in ws.parents or ws in rec_ws.parents:
            return True
    return False


def _fast_git_root(path: Path) -> Path | None:
    """零子进程开销定位给定路径最近的 Git 仓库根（同时支持常规 .git 目录与 worktree/submodule .git 文件）。"""
    cur = path if path.is_dir() else path.parent
    for cand in (cur, *cur.parents):
        try:
            if (cand / ".git").exists():
                return cand
        except OSError:
            return None
    return None


def _same_canonical_project(path_a: Path, path_b: Path) -> bool:
    """严格项目边界判定：精确同目录，或同属一个 Git 仓库根（自动隔离嵌套但独立的子 Git 仓库及未绑定的子项目）。"""
    ra = path_a.resolve()
    rb = path_b.resolve()
    if ra == rb:
        return True
    git_a = _fast_git_root(ra)
    git_b = _fast_git_root(rb)
    if git_a is not None and git_b is not None:
        return git_a == git_b
    return False


def _make_group_authorizer(group: tuple[Path, ...]) -> Callable[[str], bool]:
    """构建带路径级缓存的严格项目组授权校验闭包，万行记录扫描零重复磁盘/路径开销。"""
    group_targets = [(ws, _fast_git_root(ws)) for ws in group]
    memo: dict[str, bool] = {}

    def _check(record_ws_raw: str) -> bool:
        hit = memo.get(record_ws_raw)
        if hit is not None:
            return hit
        try:
            rec_ws = Path(record_ws_raw).resolve()
        except OSError:
            memo[record_ws_raw] = False
            return False
        rec_git = _fast_git_root(rec_ws)
        ok = any(
            rec_ws == ws or (rec_git is not None and ws_git is not None and rec_git == ws_git)
            for ws, ws_git in group_targets
        )
        memo[record_ws_raw] = ok
        return ok

    return _check


def _ws_authorized_in_group(record_ws_raw: str, group: tuple[Path, ...]) -> bool:
    """严格授权判定：用于 peer_reply 跨轮访问、remove_pin 删除及 list_pins/count_active_pins 项目共识归属。"""
    return _make_group_authorizer(group)(record_ws_raw)


class BridgeLedger:
    """线程安全的本地 0600 SQLite 多端协同账本。"""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.db_path.parent, 0o700)
        self._init_db()

    def _ensure_private_permissions(self) -> None:
        """原子创建并强制核验账本主库及 SQLite 辅助文件权限严格为 0600，不达标则拒绝写入。"""
        if not self.db_path.exists():
            fd = os.open(str(self.db_path), os.O_CREAT | os.O_RDWR, 0o600)
            os.close(fd)
        os.chmod(self.db_path, 0o600)
        actual = stat.S_IMODE(self.db_path.stat().st_mode)
        if actual != 0o600:
            raise PermissionError(f"共享账本权限核验失败（期望 0600，实际 {oct(actual)}）：{self.db_path}")
        for suffix in ("-wal", "-shm", "-journal"):
            aux = Path(str(self.db_path) + suffix)
            if aux.exists():
                os.chmod(aux, 0o600)

    def _connect(self) -> sqlite3.Connection:
        self._ensure_private_permissions()
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(_SCHEMA_SQL)
            existing_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(exchanges)").fetchall()
            }
            for col_name, col_def in _EXCHANGE_MIGRATIONS:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE exchanges ADD COLUMN {col_name} {col_def}")
            conn.commit()
        finally:
            conn.close()
        self._ensure_private_permissions()

    def _workspace_group(self, workspace: Path, linked_workspaces: Iterable[Path] = ()) -> tuple[Path, ...]:
        base = workspace.resolve()
        auto_linked = self.linked_workspaces_for(base)
        out: list[Path] = [base]
        seen = {base}
        for p in (*linked_workspaces, *auto_linked):
            rp = Path(p).resolve()
            if rp not in seen:
                seen.add(rp)
                out.append(rp)
        return tuple(out)

    def workspace_in_group(
        self,
        record_ws_raw: str,
        workspace: Path,
        *,
        linked_workspaces: Iterable[Path] = (),
    ) -> bool:
        """严格校验某条记录所属工作区是否与当前主目录（或显式绑定的关联目录）同属一个规范化项目，拒绝嵌套独立项目越权。"""
        group = self._workspace_group(workspace, linked_workspaces)
        return _ws_authorized_in_group(record_ws_raw, group)

    # ------------------------------------------------------------------
    # 1. 跨端会话交互记录（支持多轮 parent_exchange_id 追问链路）
    # ------------------------------------------------------------------
    def record(
        self,
        *,
        workspace: Path,
        kind: str,
        source_runtime: str,
        target_runtime: str,
        task: str,
        response: dict[str, Any],
        target_model: str = "",
        target_session_id: str = "",
        sandbox_mode: str = "read-only",
        dissatisfaction: str = "",
        summary: str = "",
        evidence: list[dict[str, Any]] | None = None,
        worktree_path: str = "",
        worktree_digest: str = "",
        status: str = "ok",
        parent_exchange_id: str = "",
        round_index: int = 1,
        resumed_from_session: str = "",
    ) -> dict[str, Any]:
        ex_id = f"ex-{uuid.uuid4().hex[:12]}"
        ts = time.time()
        iso = _iso_now(ts)
        ws_str = str(workspace.resolve())
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO exchanges (
                    id, created_at, created_iso, workspace, kind,
                    source_runtime, target_runtime, target_model, target_session_id,
                    sandbox_mode, task, dissatisfaction, summary,
                    response_json, evidence_json, worktree_path, worktree_digest, status,
                    parent_exchange_id, round_index, resumed_from_session
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ex_id, ts, iso, ws_str, kind,
                    source_runtime, target_runtime, target_model, target_session_id,
                    sandbox_mode, task, dissatisfaction, summary,
                    json.dumps(response, ensure_ascii=False),
                    json.dumps(evidence or [], ensure_ascii=False),
                    worktree_path, worktree_digest, status,
                    parent_exchange_id, int(round_index), resumed_from_session,
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return {
            "id": ex_id,
            "created_at": ts,
            "created_iso": iso,
            "workspace": ws_str,
            "kind": kind,
            "source_runtime": source_runtime,
            "target_runtime": target_runtime,
            "target_model": target_model,
            "target_session_id": target_session_id,
            "sandbox_mode": sandbox_mode,
            "summary": summary,
            "worktree_path": worktree_path,
            "worktree_digest": worktree_digest,
            "status": status,
            "parent_exchange_id": parent_exchange_id,
            "round_index": int(round_index),
            "resumed_from_session": resumed_from_session,
        }

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "created_iso": row["created_iso"],
            "workspace": row["workspace"],
            "kind": row["kind"],
            "source_runtime": row["source_runtime"],
            "target_runtime": row["target_runtime"],
            "target_model": row["target_model"],
            "target_session_id": row["target_session_id"],
            "sandbox_mode": row["sandbox_mode"],
            "task": row["task"],
            "dissatisfaction": row["dissatisfaction"],
            "summary": row["summary"],
            "response": json.loads(row["response_json"] or "{}"),
            "evidence": json.loads(row["evidence_json"] or "[]"),
            "worktree_path": row["worktree_path"],
            "worktree_digest": row["worktree_digest"],
            "status": row["status"],
            "parent_exchange_id": row["parent_exchange_id"] if "parent_exchange_id" in keys else "",
            "round_index": int(row["round_index"]) if "round_index" in keys else 1,
            "resumed_from_session": row["resumed_from_session"] if "resumed_from_session" in keys else "",
        }

    def recent_for_workspace(
        self,
        workspace: Path,
        *,
        linked_workspaces: Iterable[Path] = (),
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        group = self._workspace_group(workspace, linked_workspaces)
        is_auth = _make_group_authorizer(group)
        conn = self._connect()
        out: list[dict[str, Any]] = []
        try:
            cur = conn.execute("SELECT * FROM exchanges ORDER BY created_at DESC")
            for r in cur:
                if is_auth(r["workspace"]):
                    out.append(self._row_to_dict(r))
                    if len(out) >= limit:
                        break
        finally:
            conn.close()
        return out

    def get(self, exchange_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM exchanges WHERE id = ?", (exchange_id,)).fetchone()
            return self._row_to_dict(row) if row else None
        finally:
            conn.close()

    def get_exchange_chain(self, exchange_id: str, *, max_depth: int = 12) -> list[dict[str, Any]]:
        """回溯获取从首轮到指定 exchange_id 的完整多轮对话链（按时间正序）。"""
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        cur_id = exchange_id
        while cur_id and cur_id not in seen and len(chain) < max_depth:
            seen.add(cur_id)
            item = self.get(cur_id)
            if item is None:
                break
            chain.append(item)
            cur_id = str(item.get("parent_exchange_id") or "")
        chain.reverse()
        return chain

    def search(
        self,
        workspace: Path,
        query: str,
        *,
        linked_workspaces: Iterable[Path] = (),
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        q = query.strip().casefold()
        if not q:
            return []
        hits: list[dict[str, Any]] = []
        for item in self.recent_for_workspace(workspace, linked_workspaces=linked_workspaces, limit=60):
            blob = f"{item['task']} {item['dissatisfaction']} {item['summary']} {json.dumps(item['response'], ensure_ascii=False)}".casefold()
            if q in blob:
                hits.append(item)
                if len(hits) >= limit:
                    break
        return hits

    # ------------------------------------------------------------------
    # 2. 项目置顶共识板（Project Pinboard：跨 N 个软件持久化硬约束与决策）
    # ------------------------------------------------------------------
    def add_pin(
        self,
        workspace: Path,
        *,
        title: str,
        content: str,
        author_runtime: str,
        category: str = "decision",
    ) -> dict[str, Any]:
        cat = category if category in VALID_PIN_CATEGORIES else "decision"
        pin_id = f"pin-{uuid.uuid4().hex[:10]}"
        ts = time.time()
        iso = _iso_now(ts)
        ws_str = str(workspace.resolve())
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO project_pins (id, created_at, created_iso, workspace, category, title, content, author_runtime, active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (pin_id, ts, iso, ws_str, cat, title.strip(), content.strip(), author_runtime),
            )
            conn.commit()
        finally:
            conn.close()
        return {
            "id": pin_id,
            "created_at": ts,
            "created_iso": iso,
            "workspace": ws_str,
            "category": cat,
            "title": title.strip(),
            "content": content.strip(),
            "author_runtime": author_runtime,
            "active": True,
        }

    def list_pins(
        self,
        workspace: Path,
        *,
        linked_workspaces: Iterable[Path] = (),
        include_inactive: bool = False,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        """先按 active 状态与严格项目组归属过滤，再按优先级（constraint > decision > milestone > note）截断返回，杜绝被其他项目挤占。"""
        group = self._workspace_group(workspace, linked_workspaces)
        is_auth = _make_group_authorizer(group)
        conn = self._connect()
        out: list[dict[str, Any]] = []
        try:
            where_clause = "" if include_inactive else "WHERE active = 1 "
            sql = (
                f"SELECT * FROM project_pins {where_clause}"
                "ORDER BY CASE category "
                "  WHEN 'constraint' THEN 0 "
                "  WHEN 'decision' THEN 1 "
                "  WHEN 'milestone' THEN 2 "
                "  ELSE 3 END ASC, created_at DESC"
            )
            for r in conn.execute(sql):
                if is_auth(r["workspace"]):
                    out.append({
                        "id": r["id"],
                        "created_at": r["created_at"],
                        "created_iso": r["created_iso"],
                        "workspace": r["workspace"],
                        "category": r["category"],
                        "title": r["title"],
                        "content": r["content"],
                        "author_runtime": r["author_runtime"],
                        "active": bool(r["active"]),
                    })
                    if len(out) >= limit:
                        break
        finally:
            conn.close()
        return out

    def count_active_pins(
        self,
        workspace: Path,
        *,
        linked_workspaces: Iterable[Path] = (),
    ) -> int:
        group = self._workspace_group(workspace, linked_workspaces)
        is_auth = _make_group_authorizer(group)
        conn = self._connect()
        count = 0
        try:
            for r in conn.execute("SELECT workspace FROM project_pins WHERE active = 1"):
                if is_auth(r["workspace"]):
                    count += 1
        finally:
            conn.close()
        return count

    def remove_pin(
        self,
        pin_id: str,
        *,
        workspace: Path | None = None,
        linked_workspaces: Iterable[Path] = (),
    ) -> bool:
        conn = self._connect()
        try:
            row = conn.execute("SELECT workspace, active FROM project_pins WHERE id = ?", (pin_id,)).fetchone()
            if row is None or not int(row["active"]):
                return False
            if workspace is not None:
                group = self._workspace_group(workspace, linked_workspaces)
                if not _ws_authorized_in_group(row["workspace"], group):
                    raise ValueError(f"拒绝跨项目移除置顶记录：{pin_id} 不属于当前工作区或关联项目组")
            cur = conn.execute("UPDATE project_pins SET active = 0 WHERE id = ? AND active = 1", (pin_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # 3. 定向/广播跨端交接信箱（Peer Inbox：支持 * 广播且按接收端独立已读）
    # ------------------------------------------------------------------
    def post_message(
        self,
        workspace: Path,
        *,
        from_runtime: str,
        to_runtime: str,
        body: str,
        subject: str = "",
        related_exchange_id: str = "",
    ) -> dict[str, Any]:
        msg_id = f"msg-{uuid.uuid4().hex[:10]}"
        ts = time.time()
        iso = _iso_now(ts)
        ws_str = str(workspace.resolve())
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO inbox_messages (
                    id, created_at, created_iso, workspace, from_runtime, to_runtime,
                    subject, body, related_exchange_id, read_by_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]')
                """,
                (msg_id, ts, iso, ws_str, from_runtime, to_runtime, subject.strip(), body.strip(), related_exchange_id.strip()),
            )
            conn.commit()
        finally:
            conn.close()
        return {
            "id": msg_id,
            "created_at": ts,
            "created_iso": iso,
            "workspace": ws_str,
            "from_runtime": from_runtime,
            "to_runtime": to_runtime,
            "subject": subject.strip(),
            "body": body.strip(),
            "related_exchange_id": related_exchange_id.strip(),
            "read_by": [],
        }

    def inbox_for_runtime(
        self,
        workspace: Path,
        runtime: str,
        *,
        linked_workspaces: Iterable[Path] = (),
        unread_only: bool = True,
        mark_read: bool = False,
        limit: int = 15,
    ) -> list[dict[str, Any]]:
        group = self._workspace_group(workspace, linked_workspaces)
        is_auth = _make_group_authorizer(group)
        conn = self._connect()
        out: list[dict[str, Any]] = []
        updates: list[tuple[str, str]] = []
        try:
            cur = conn.execute("SELECT * FROM inbox_messages ORDER BY created_at DESC")
            for r in cur:
                target = str(r["to_runtime"])
                sender = str(r["from_runtime"])
                if target == "*":
                    if sender == runtime:
                        continue
                elif target != runtime:
                    continue
                if not is_auth(r["workspace"]):
                    continue
                try:
                    read_by = list(json.loads(r["read_by_json"] or "[]"))
                except ValueError:
                    read_by = []
                is_unread = runtime not in read_by
                if unread_only and not is_unread:
                    continue
                if mark_read and is_unread:
                    read_by.append(runtime)
                    updates.append((json.dumps(read_by, ensure_ascii=False), r["id"]))
                out.append({
                    "id": r["id"],
                    "created_at": r["created_at"],
                    "created_iso": r["created_iso"],
                    "workspace": r["workspace"],
                    "from_runtime": sender,
                    "to_runtime": target,
                    "subject": r["subject"],
                    "body": r["body"],
                    "related_exchange_id": r["related_exchange_id"],
                    "unread": is_unread,
                    "read_by": read_by,
                })
                if len(out) >= limit:
                    break
            if updates:
                conn.executemany("UPDATE inbox_messages SET read_by_json = ? WHERE id = ?", updates)
                conn.commit()
        finally:
            conn.close()
        return out

    # ------------------------------------------------------------------
    # 4. 关联工作区目录组绑定（解决同一项目在不同软件打开平行目录时的跨端同步）
    # ------------------------------------------------------------------
    def link_workspaces(self, primary: Path, peers: Iterable[Path], *, note: str = "") -> list[str]:
        base = str(primary.resolve())
        ts = time.time()
        conn = self._connect()
        try:
            for peer in peers:
                other = str(Path(peer).resolve())
                if other == base:
                    continue
                a, b = sorted((base, other))
                conn.execute(
                    "INSERT OR REPLACE INTO workspace_links (ws_a, ws_b, created_at, note) VALUES (?, ?, ?, ?)",
                    (a, b, ts, note.strip()),
                )
            conn.commit()
        finally:
            conn.close()
        return [str(p) for p in self.linked_workspaces_for(primary)]

    def unlink_workspaces(self, primary: Path, peers: Iterable[Path] | None = None) -> int:
        base = str(primary.resolve())
        conn = self._connect()
        removed = 0
        try:
            if peers:
                for peer in peers:
                    other = str(Path(peer).resolve())
                    a, b = sorted((base, other))
                    cur = conn.execute("DELETE FROM workspace_links WHERE ws_a = ? AND ws_b = ?", (a, b))
                    removed += cur.rowcount
            else:
                cur = conn.execute("DELETE FROM workspace_links WHERE ws_a = ? OR ws_b = ?", (base, base))
                removed += cur.rowcount
            conn.commit()
        finally:
            conn.close()
        return removed

    def linked_workspaces_for(self, workspace: Path) -> list[Path]:
        """按无向图连通分量解析与当前目录（或其父项目目录）绑定的全部关联目录。"""
        ws = workspace.resolve()
        conn = self._connect()
        adj: dict[str, set[str]] = {}
        try:
            rows = conn.execute("SELECT ws_a, ws_b FROM workspace_links").fetchall()
            for r in rows:
                a, b = str(r["ws_a"]), str(r["ws_b"])
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
        finally:
            conn.close()

        if not adj:
            return []

        seeds: list[str] = []
        for node in adj:
            try:
                np = Path(node).resolve()
            except OSError:
                continue
            if _same_canonical_project(np, ws):
                seeds.append(node)
        if not seeds:
            return []

        visited = set(seeds)
        queue: deque[str] = deque(seeds)
        while queue:
            cur = queue.popleft()
            for nxt in adj.get(cur, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)

        out: list[Path] = []
        for item in sorted(visited):
            p = Path(item)
            if p != ws and p.is_dir():
                out.append(p)
        return out
