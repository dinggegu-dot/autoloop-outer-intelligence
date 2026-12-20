# Autoloop v3 PRD — 多软件通用原生直连协同总线（Universal Coding-Agent Interop Bus）

## 1. 谁遇到了什么困难，改完后能怎样使用？

- **真实痛点**：开发者与 AI Builder 日常往往同时在 **Google Antigravity（AGY）**、**OpenAI Codex**、**Anthropic Claude Code** 与 **DeepSeek Harness（DSH）** 等多个原生桌面/终端软件间推进同一个项目。不同工具各有盲区与擅长点，但各家的会话历史、项目硬约束与最新磁盘进度彼此彻底割裂：
  1. 想请另一家软件帮忙审稿或换个思路优化，传统做法需要人工生成 `/handoff` 交接词、切窗口粘贴背景、再手动搬回意见；
  2. 只做单回合呼叫不够——改完后没法在**对方的原会话上下文**里继续第 2、第 3 轮追问、辩论或复核；
  3. 30 轮前定下的项目硬约束容易被聊天窗口滑出遗忘；同一个项目在两个软件里打开了平行关联目录（如 `职业规划` 与 `艺术`）就会互相失联。
- **改完后怎样使用**：不造第三方网页壳、不改变任何软件原生交互手感、不额外买中转云 API。将 `autoloop-bridge` 作为**纯本机标准 MCP Server + CLI** 同时挂载到本机全部 AI 编程软件后，用户在任一软件窗口内一句话即可：
  - **单端互审/求优化**（`peer_audit` / `peer_optimize`）并通过 `peer_reply` **优先原生续接对端同一会话**（调用 `codex exec resume` / `agy --resume` / `claude -r` / `dsh --session-id`；反向回问或原会话失效时自动回退为携带围栏历史链的新会话，由 `native_session_resumed` 明示）；
  - **多软件并发盲审会诊**（`peer_panel`）：基于会诊启动前冻结的同一份上下文快照，并发召集 1~6 个非当前宿主的已就绪对端软件独立盲审，杜绝同轮结果互相污染，自动隔离单端异常并汇总跨引擎共识焦点；
  - **跨全网持久共享记忆与信箱**（`peer_pin_memory` / `peer_send_message` / `peer_link_workspaces`）：支持 `constraint` / `decision` / `milestone` / `note` 四类置顶记忆（跨端请求按 `constraint` 最高优先最多携带 25 条并标明省略数）；随时切去任意软件输入「同步进度」（`peer_sync_context`），秒级对齐各端最新对话、未读交接便签与磁盘 `git diff / mtime` 客观真相。
- **一键验收操作与预期结果**：
  1. 在终端运行 `python3 -B scripts/check.py`，全部离线回归单测（含跨项目越权拒绝、非 macOS/缺失 Seatbelt 拒绝启动、盲审快照冻结、收件箱副作用、README↔MCP 注解一致性等）100% 通过；
  2. 在已登录宿主环境运行 `python3 -B scripts/live_probe.py --mode roundtrip`，第 1 轮跨软件只读审计返回结构化报告与 `ex-xxxx`，第 2 轮 `peer_reply` 原生 resume 对端同一 `session_id` 完成连续复核并落入 `0600` 共享账本。

## 2. 本次升级范围与引擎能力边界

1. **通用插件化引擎协议（4 大内置原生适配器 + `harnesses.json` 零代码接入）**：
   - `codex`：SQLite WAL 安全直读 + 原生 `read-only / workspace-write` 沙箱 + `codex exec resume` + 原生附图/模型覆盖；
   - `antigravity`：`conversation_summaries.db` + 实时 `transcript.jsonl` + Artifacts 直读 + Apple `EQHXZ8M8AV` 代码签名核验 + macOS S2 Seatbelt + `agy --resume` + 原生附图/模型覆盖；
   - `claude_code`：`~/.claude/projects/*/*.jsonl` 事件级真实 `cwd` 直读（兼容中文路径）+ macOS S2 Seatbelt + `--strict-mcp-config` + `claude -p -r` + 原生附图/模型覆盖；
   - `deepseek`：明文 JSONL 原生直读，压缩 `session.v4.jsonl.zstd` 自动按 Python 3.14+ 标准库 / 本机 Node ≥22.15 / `zstd` CLI 优先级解码（在 `probe()` 中显式报告 `zstd_session_read`）；执行侧复用 `dsh --profile headless --json` 原生沙箱与 `--session-id` 续聊，对不支持的图片附件、单次 `model` 覆盖及工作区外只读目录显式抛出 `unsupported_capability` 错误而非静默丢弃；
   - `CustomCliBridgeDriver`：通过 `~/.local/share/autoloop-bridge/harnesses.json` 声明式挂载新 CLI，**严格要求受验证的 macOS S2 Seatbelt（`sandbox-exec`）**，非 macOS 或缺失沙箱时一律拒绝执行。

## 3. 核心取舍与安全边界

- **主目录绝对防互踩 + 严格项目组隔离**：除 `peer_try_in_worktree` 写入独立 detach `git worktree` 外，所有跨软件呼叫对项目文件严格只读；`peer_reply` 与 `peer_pin_memory(remove)` 强制校验目标记录是否属于当前主工作区或已绑定项目组，杜绝跨项目串读或篡改。
- **跨软件凭据互锁与证据围栏**：Seatbelt 与 `FORBIDDEN_HOME_SUBPATHS` 双向封锁 `~/.ssh`、`~/.aws`、`~/.codex/auth.json`、`~/.claude.json`、`~/.claude/settings.json`、`~/.dsh/.credentials.yaml` 等私密凭据；所有历史文本及 `peer_pin_memory` 的 `add/list/search` 输出均强制脱敏并包裹于 `<peer_context_evidence>` 围栏内。
- **双重防递归死循环**：子进程注入 `AUTOLOOP_BRIDGE_DEPTH=1` 服务端硬拦截 + 子 CLI 禁用嵌套 MCP 加载。
