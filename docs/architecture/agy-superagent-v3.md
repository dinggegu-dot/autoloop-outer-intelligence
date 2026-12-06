# Autoloop 双 CLI（Codex CLI + Antigravity CLI）平权架构说明

本架构实现 **一套 Agent、双软件引擎完全平权、零独立 API Key**：所有外层、内层与旁路 Agent 均通过统一驱动契约 `RuntimeDriver` 调用本机已登录的 **Codex CLI / App Server** 或 **Google Antigravity CLI（`agy`，复用 Ultra 5x 订阅）**，支持任意角色自由切换模型和跨软件混搭，彻底不依赖独立 `GEMINI_API_KEY` 或 `google-antigravity` Python SDK 计费。

## 统一驱动层与三种平权模式

实现位于 [drivers/__init__.py](../../网页工作台/superagent/drivers/__init__.py)：

- **`CodexDriver`**（[codex_driver.py](../../网页工作台/superagent/drivers/codex_driver.py)）：封装本机已登录 Codex CLI / App Server。
- **`AgyDriver`**（[agy_driver.py](../../网页工作台/superagent/drivers/agy_driver.py)）：统一封装本机 `agy` CLI（探测 `~/.local/share/autoloop/antigravity/agy` 及系统安装路径，核验 Apple Developer ID `EQHXZ8M8AV` 代码签名，并通过 `agy models` 动态发现当前账号已解锁模型）。

两个驱动提供完全对等的三种执行模式：

| 执行模式 | 适用角色 | 能力与安全边界 |
| --- | --- | --- |
| `structured-only` | 外层接单与决策板、验收契约设计、跨阶段协调、旁路管家 | 纯只读结构化 JSON 推演，禁用全部文件/命令/网络/MCP 工具。跨阶段协调器的 4 项只读证据由宿主预先核对注入快照。 |
| `workspace-ro` | 只读顾问、复杂设计顾问、独立复核、影子验收 | 直接挂载隔离工作区自主检索大仓库（脱离旧 180KB 整包限制），通过 S2 单层 Seatbelt 封禁写操作、命令执行与敏感个人目录；从 `stream-json` 工具事件采集带 SHA-256 的 `candidate_reads` 实证。 |
| `workspace-rw` | 负责人、大仓库编码执行者、并行工作包 Worker | 在独立工作区或零拷贝隔离 `git worktree` 中原生多轮读文件、改多文件并运行沙箱测试，最终按 `--json-schema` 返回结构化交付回执。AGY 采用经 WP0 实机探针验证并加固的 **S2 单层 Seatbelt**（默认启用 Apple Developer ID `EQHXZ8M8AV` 签名核验，全局默认禁写 `(deny file-write*)` 仅精确放行当前工作区与 staging，封禁个人敏感目录/凭据文件与本地 `8765/8766/8767/64308/64309/8876` 及动态灰度端口，拦截外网/浏览器/MCP/子 Agent 工具）。 |

## Profile v7 与大仓库 Worktree

- **Profile v7（`UNIFIED_CLI_PARITY_VERSION = 7`）**（[team_profiles.py](../../网页工作台/superagent/team_profiles.py)）：统一纳管外层（`intake`/`acceptance`/`coordinator`）、内层（`lead`/`advisor`/`design_advisor`/`implementer`/`reviewer`）与旁路（`steward`）全部角色；建单时校验当前实时模型目录并冻结快照，向前完全兼容历史 v1–v6 工单。
- **动态按实际厂商授权**（[outer_workbench.py](../../网页工作台/outer_workbench.py)、[outer_intake.py](../../网页工作台/superagent/outer_intake.py)、[formal_outer_canary.py](../../scripts/formal_outer_canary.py)）：纯 Antigravity 工单只申请 Google Antigravity 发送许可且 0 次调用 Codex；纯 Codex 工单只申请 Codex；混搭工单同时列明两家软件。
- **大仓库隔离 Worktree**（[worktree_manager.py](../../网页工作台/superagent/worktree_manager.py)）：当目标为超过 200 文件的大型 Git 仓库时，`manifest()` 与并行编排器自动切换至 `git worktree` + `git_changeset_manifest` 变更集摘要，并强制校验并行工作包的独占写域前缀。

## 工作台「Agent 中枢」与旁路管家

- `/api/outer/runtime-status`（[registry.py](../../网页工作台/superagent/drivers/registry.py)）实时回报 Codex CLI 与 Antigravity CLI 的在线状态、模型数与签名核验结果；原 `/api/outer/agy-status` 保留兼容旧测试契约。
- 默认分工提供 **「全 Codex」「全 Antigravity（Ultra 5x）」「跨软件混搭」** 一键预设及 4 大职责分组卡片（展开「高级微调」可逐项调整全部 9 个独立角色）。
- `/api/outer/apply_steward_insight` 支持对旁路管家建议执行「本人确认后采纳推荐路由（走 CAS 409 版本保护）」「暂不处理」与「恢复显示」。

## 验证入口

- 离线全量回归：`python3 -B scripts/check.py`（覆盖双 CLI 驱动、外层纯 AGY 与大仓库 worktree、统一编排、网关及全部前端模块单测）。
- 隔离实机探针（仅用 `/private/tmp` 合成 260 文件大仓库）：`python3 -B scripts/probe_agy_workspace_modes.py --model gemini-4-neon --effort low`。
