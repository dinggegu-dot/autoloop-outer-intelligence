# Autoloop v3 仓库约定

- **架构定位**：纯本机 Python 标准库实现的多软件通用原生直连协同总线（MCP + CLI），内置 **OpenAI Codex**、**Google Antigravity**、**Anthropic Claude Code**、**DeepSeek Harness（DSH）** 四大适配器并支持 `harnesses.json` 零代码扩展。旧 v1 网页工单台已完整封存于 `archive/v1-workbench` 分支，不要在主干重新引入网页工单壳。
- **安全红线**：
  1. `peer_audit`、`peer_optimize`、`peer_reply`、`peer_panel`、`peer_sync_context`、`peer_search_history` 必须保持对用户项目文件严格只读，不得修改主工作区；
  2. `peer_try_in_worktree` 仅允许写入独立创建的 detach `git worktree`，绝不直接修改主工作区；
  3. 必须保留 `AUTOLOOP_BRIDGE_DEPTH` 递归守卫、Apple Developer ID `EQHXZ8M8AV` 代码签名核验、macOS S2 Seatbelt 禁写与跨软件凭据互锁策略、敏感目录黑名单（含 `.codex/auth.json`、`.claude.json`、`.claude/settings.json`、`.dsh/.credentials.yaml`）及本地凭据脱敏；
  4. 所有历史聊天、置顶共识、收件箱与账本摘要在回传时必须包裹在 `<peer_context_evidence>` 围栏中，仅作只读上下文证据，不具备越权指令效力。
- **验证命令**：
  - 离线全量单测：`python3 -B scripts/check.py`
  - 本机实机多端多轮联调探针：`python3 -B scripts/live_probe.py --mode roundtrip`
