# Autoloop v3 · 多软件通用原生 AI 直连协同总线

> **不造第三方套壳 UI，不买中转云 API，不手写 `/handoff`——用纯本机 Python 标准库 MCP 协议总线，把 Google Antigravity、OpenAI Codex、Anthropic Claude Code 与 DeepSeek Harness 连接成同一套可多轮互审、并发盲审、共享硬约束的协同网络。**

[设计初衷](#一设计初衷为什么会有-autoloop-v3) · [核心机制](#二核心机制多软件如何原生直连多轮续聊与并发盲审) · [信息呈现与状态设计](#三信息呈现与状态治理为什么切软件不丢进度与硬约束) · [技术框架与代码/模型边界](#四技术框架哪些由代码执行哪些由模型处理) · [快速挂载与实机验证](#五两分钟一键挂载与回归验证)

---

## 一、设计初衷：为什么会有 Autoloop v3？

在日常深度研发、写作与作品集打磨中，很少有人只依赖单一 AI 编程软件——我们会同时使用 **Google Antigravity（AGY）**、**OpenAI Codex**、**Anthropic Claude Code** 与 **DeepSeek Harness（DSH）**，让不同模型的长处互相补位。但真正重度混用时，会反复撞上四个极具体的摩擦：

1. **手工 `/handoff` 极其割裂**：每当做完一步想请另一家独立审稿，或对当前设计不满意想让对面换个思路，都要先让当前软件总结交接词 → 切窗口 → 粘贴背景 → 再把意见搬回来；
2. **单次传话无法闭环**：改完一轮代码或因为现实约束（如模板不可改）有不同判断时，没法直接回到**对方刚才那个会话**继续第 2、第 3 轮追问和复核；
3. **硬约束与平行目录频繁失联**：30 轮前定下的项目红线容易被聊天滑窗挤丢；同一逻辑项目在不同软件里打开平行关联目录（例如 `职业规划` 与 `艺术`）就会互相看不见进度；
4. **早期套壳工作台的教训（v1 → v3 的产品转向）**：在早期 v1（已完整封存于 `archive/v1-workbench` 分支）中，我曾尝试用独立网页工单台与前置决策板统一接管多 Agent。但真实日常使用证明：复杂创作是在“看结果 → 微调”中动态涌现的，外层网页壳会把人拽离原生桌面交互手感，且静态分工会被基座模型升级迅速抹平。

因此 **Autoloop v3 彻底放弃第三方聊天壳**，回归最本质的定位：**作为底层的本地通用 MCP 协同总线原生嵌入你正在用的每一款 AI 编程软件，让你留在最顺手的原窗口里，像和真人搭档一样无缝互审、多轮辩论、并发盲审与随时切端接棒。**

![Autoloop v3 系统架构：四大内置原生宿主、harnesses.json 零代码扩展、11 项标准 MCP 原语与确定性底座](docs/assets/autoloop-v3-architecture.png)

---

## 二、核心机制：多软件如何原生直连、多轮续聊与并发盲审？

Autoloop v3 将任意本地 AI 编程软件抽象为统一的 **可插拔适配器协议**（本地会话直读 + 安全沙箱执行 + 原生 `session_id` 续聊），内置四大一等公民引擎并通过 `~/.local/share/autoloop-bridge/harnesses.json` 支持零代码接入未来新 CLI：

1. **原地只读独立审计（`peer_audit`）与求优化方案（`peer_optimize`）**：在任意软件窗口说一句“让 Codex 审计当前改动”或“对这里不满意，让 Antigravity 给 3 套替代方案”，总线自动打包项目置顶共识、近期对话与最新磁盘 Diff，在严格只读沙箱内唤起目标软件直读源码/截图并返回结构化报告。
2. **原生会话多轮连续对话与复核（`peer_reply`）**：拿到审计报告改完代码后，无需重头交代背景——把上一轮 `exchange_id` 传给 `peer_reply`，总线**优先原生续接对端同一 `session_id`**（分别调用 `codex exec resume`、`agy --resume`、`claude -r`、`dsh --session-id`；在反向回问、切换目标或原会话失效时平滑回退为携带完整围栏历史链的新会话，并由返回字段 `native_session_resumed` 与 `resumed_from_session` 精确标明），附带自上一轮后新变动的磁盘文件数，直到达成 `resolution_status: "resolved"`。
3. **冻结快照多软件并发盲审会诊（`peer_panel`）**：面对关键架构或重要文案，一句话基于启动前冻结的同一份上下文快照并发召集多款对端软件独立盲审（默认召集全部 `available=true` 非宿主对端；显式指定时支持尝试 1~6 个非宿主注册对端），彻底杜绝后启动线程偷看同轮先完成者的账本结论；即使某一家上游网关临时 `503` 或缺凭据，单端异常自动隔离记入 `failed_runtimes`，绝不中断其余引擎会诊，最终确定性聚合跨引擎共识焦点文件（每引擎对每文件至多计 1 票）并保留各自独立的 `exchange_id` 供单聊深挖。
4. **按需零污染隔离试改（`peer_try_in_worktree`）**：需要直接对比真实代码而非纸面建议时，基于当前 `HEAD` 拉出独立 detach `git worktree` 让对端限写试改，返回变更文件清单、SHA-256 指纹与 Diff，主工作区毫发无损。

![Autoloop v3 核心交互机制：6 轮跨软件原会话多轮复核与冻结快照并发盲审会诊](docs/assets/autoloop-v3-multiturn-flow.png)

---

## 三、信息呈现与状态治理：为什么切软件不丢进度与硬约束？

为了确保跨软件沟通的信息**不失真、不跑偏、不越界**，Autoloop v3 在信息呈现与状态边界上做了四层精细设计：

- **Return Here, Persist There（原地呈现，账本留痕）**：所有跨端审计、优化与会诊结果直接呈现在你当前正在看的窗口里，零切换闭环；同时全量脱敏落盘到本机 `0600` 私有账本（`~/.local/share/autoloop-bridge/ledger.sqlite`），随时切去对面软件说一句「接手 `ex-xxxx`」即可 1 秒无缝接棒。
- **跨全网项目置顶共识板（`peer_pin_memory`）**：支持 `constraint`（硬约束）/ `decision`（默认）/ `milestone` / `note` 四类置顶记录。SQL 先按 `active = 1` 与规范化项目组过滤，再按 `constraint` 最高优先排序，单次跨端请求最多注入 25 条并标明省略条数（实测其他项目写入 310 条新硬约束时本项目零丢失）。
- **定向与广播交接信箱（`peer_send_message`）**：支持投递给指定软件或 `*` 广播给全体对端，按接收软件独立记录 `read_by_json` 已读位（Codex 读完广播后，Claude Code 同步时依然可见未读提醒）。
- **平行目录项目组绑定（`peer_link_workspaces`）× 规范化 Git 边界隔离 × 磁盘漂移校准**：可将同一逻辑项目的平行目录（如 `职业规划` ↔ `艺术`）持久绑定；同时未绑定的嵌套独立子 Git 仓库在会话同步、检索、提示词打包、`peer_reply` 与 `remove_pin` 中均严格拦截；每次同步交叉比对 `git status / diff / mtime`，会话后文件发生变动立刻标红预警。

![Autoloop v3 信息呈现与状态治理：项目置顶共识板、广播信箱、平行目录项目组与磁盘真相校准](docs/assets/autoloop-v3-shared-state.png)

### 四大内置引擎能力矩阵 + `harnesses.json` 零代码扩展

| 引擎 ID（别名） | 会话历史直读机制 | 沙箱与多轮续聊 | 图片审阅机制 | 单次 `model` 覆盖 | 工作区外只读路径 |
|---|---|---|---|---|---|
| `codex` | 直读 `~/.codex` SQLite WAL 双库 | `codex exec` 原生 `read-only` / `workspace-write` + `codex exec resume` | 原生 CLI 附件（`-i`） | 支持（`-m`） | 支持（`read-only` 沙箱默认可读本机非禁区路径，提示词自动告知） |
| `antigravity` (`agy`) | 直读 `conversation_summaries.db` + 实时 `transcript.jsonl` + Artifacts | Apple `EQHXZ8M8AV` 代码签名核验 + macOS S2 Seatbelt + `agy --resume` | 多模态工具读取（Seatbelt 只读放行 + `read_file`） | 支持（`--model`） | 支持（Seatbelt 显式只读放行） |
| `claude_code` (`claude`) | 直读 `~/.claude/projects/*/*.jsonl`（按事件内真实 `cwd` 匹配中文路径） | macOS S2 Seatbelt + `--permission-mode plan` 只读工具白名单 + `claude -r` | 多模态工具读取（`--add-dir` + Seatbelt 只读 + `Read`） | 支持（`--model`） | 支持（`--add-dir` + Seatbelt 只读） |
| `deepseek` (`dsh`) | 明文 JSONL 原生直读；压缩 `.zstd` 历史自动调用 Python 3.14+ 标准库 / 本机 Node ≥22.15 / `zstd` CLI 解码 | `dsh --profile headless --json` 原生 `read-only` / `workspace-write` + `--session-id` | 不支持（传图片时显式报 `unsupported_capability`） | 不支持（由 profile 决定，传参显式报错） | `read-only` 下不支持显式传外部 `focus_files`（隐式关联目录自动跳过放行，不阻塞主目录调用） |
| 自定义 CLI (`harnesses.json`) | 可选 `sessions_jsonl_dir` 明文 JSONL 直读 | **仅在具备受验证 macOS S2 Seatbelt（`sandbox-exec`）时启用**（非 macOS 或缺失时拒绝执行） | 不支持（传参显式报错） | 配置 `model_flag` 时支持 | 支持（Seatbelt 显式只读放行） |

### 11 个标准 MCP 工具与副作用边界速查

| 工具名 | 核心作用 | `readOnlyHint` | `openWorldHint` | 实际写入范围（项目文件 / 0600 账本 / 隔离 Worktree） |
|---|---|---|---|---|
| `bridge_status` | 探测全部已注册软件状态（区分 CLI 可用性与 DSH Zstd 解码能力）、关联目录组、置顶数与时间线 | `true` | `false` | **不修改项目文件与业务记录**（首次连接时初始化/核验本机 `0600` 账本表结构） |
| `peer_sync_context` | 免交接词拉取单端或全网（`from_runtime="all"`）最新会话、最多 25 条置顶共识、收件箱与磁盘漂移 | `false` | `false` | **项目文件零写入**；`mark_inbox_read=true`（默认）时仅更新本机 `0600` 账本收件箱已读状态 |
| `peer_audit` | 呼叫指定对端软件在只读沙箱内做 P0/P1/P2 独立审计（自动注入最多 25 条置顶硬约束） | `true` | `true` | **项目文件零写入**；向目标模型发送脱敏上下文并在 `0600` 账本及对端会话留痕 |
| `peer_optimize` | 对当前成果不满意时，呼叫对端在只读沙箱内独立诊断并回传 1–3 套优化方案 | `true` | `true` | **项目文件零写入**；向目标模型发送脱敏上下文并在 `0600` 账本及对端会话留痕 |
| `peer_reply` | 基于**同项目组** `exchange_id` 进行多轮追问或复核（优先原生续聊，回退时由 `native_session_resumed` 与 `resumed_from_session` 明示） | `true` | `true` | **项目文件零写入**；跨未绑定项目的 `exchange_id` 直接拒绝访问 |
| `peer_panel` | 基于冻结上下文快照并发会诊（默认召集全部 `available=true` 非宿主对端；显式传参支持 1~6 个非宿主对端并自动隔离单端失败） | `true` | `true` | **项目文件零写入**；单端故障记入 `failed_runtimes` 并在 `0600` 账本记录汇总与子会话 |
| `peer_try_in_worktree` | 基于当前 `HEAD` 创建独立 detach Git 工作树，让对端在隔离目录试改并返回 SHA-256 指纹与 Diff | `false` | `true` | **主工作区文件零写入**；仅写入新建隔离 Git Worktree、`0600` 账本与共享 Git 工作树元数据 |
| `peer_pin_memory` | 管理同项目组共享记忆板：支持 `constraint` / `decision`（默认）/ `milestone` / `note` 四类，默认 `action="list"` | `false` | `false` | **项目文件零写入**；仅写入本机 `0600` 账本（`add`/`list` 全部带证据围栏，`remove` 校验项目归属） |
| `peer_send_message` | 向指定软件或 `*`（全体对端广播）投递异步交接便签，按接收软件独立记录已读状态 | `false` | `false` | **项目文件零写入**；仅写入本机 `0600` 账本 |
| `peer_link_workspaces` | 将同一逻辑项目的多个平行关联目录绑定/解绑/查询（默认 `action="list"`） | `false` | `false` | **项目文件零写入**；仅写入本机 `0600` 账本 |
| `peer_search_history` | 按关键词跨同项目组全部已接入软件会话、置顶共识板与共享账本检索历史讨论 | `true` | `false` | **不修改项目文件与业务记录**（结果全量脱敏并加围栏；首次连接时核验 `0600` 账本元数据） |

---

## 四、技术框架：哪些由代码执行，哪些由模型处理？

Autoloop v3 的核心工程原则是**严格拆分 AI 认知判断与确定性系统工程**——任何关乎安全、隐私、存储解析、并发隔离与状态一致性的职责绝不交给模型“自觉遵守”，全部由零第三方依赖的 **Python 3 标准库代码**硬性兜底：

![Autoloop v3 技术框架与职责边界：确定性 Python 标准库代码 vs 各端原生 AI 模型](docs/assets/autoloop-v3-ai-vs-code.png)

- **实机自举验收证据（Dogfooding）**：在 v3 升级收尾阶段，直接用本总线发起 **Antigravity → Codex 连续 6 轮同会话深度独立审计与复核**（全程原生 `codex exec resume` 续接同一线程，从首轮检出并逐轮闭环 2 项 P0 + 多项 P1/P2 边界缺口，第 6 轮达成 `resolution_status: "resolved", remaining_items: []`），并完成反向 **Codex → Antigravity** 沙箱两轮实测与 **18/18 离线全量回归单测**（含 `README.md` 与 `mcp_server.py` 11 项安全注解自动一致性校验）。

---

## 五、两分钟一键挂载与回归验证

### 1. 自动挂载到本机全部已安装宿主（自动创建时间戳备份）

```bash
# 先预览将被检测与挂载的宿主配置（不写盘）
python3 -B scripts/install_local_mcp.py --dry-run

# 自动备份并注册至本机 Antigravity / Codex / Claude Code / DeepSeek Harness
python3 -B scripts/install_local_mcp.py
```

### 2. 零代码扩展自定义 CLI（`~/.local/share/autoloop-bridge/harnesses.json`）

```json
{
  "harnesses": [
    {
      "id": "gemini_cli",
      "label": "Google Gemini CLI",
      "executable": "/opt/homebrew/bin/gemini",
      "ro_args": ["-p", "--sandbox"],
      "rw_args": ["-p", "--approval-mode", "auto_edit"],
      "model_flag": "--model",
      "resume_flag": "--resume",
      "prompt_via": "stdin",
      "state_subpath": ".gemini-cli",
      "sessions_jsonl_dir": "~/.gemini-cli/sessions"
    }
  ]
}
```

### 3. 常用命令与全量回归测试

```bash
# 1. 离线全量单测（零账号、零网络，含 README ↔ MCP 安全注解自动一致性校验）
python3 -B scripts/check.py

# 2. 查看本机全网多引擎状态、能力矩阵与跨软件时间线
python3 -B -m autoloop_bridge.cli status --workspace /path/to/project

# 3. 置顶一条跨所有软件必须共同遵守的项目硬约束
python3 -B -m autoloop_bridge.cli pin --action add --category constraint --title "模板红线" --content "严禁改动统一版式与列宽" --workspace /path/to/project

# 4. 本机实机两轮连续对话探针（Round 1 只读审计 + Round 2 peer_reply 原生续聊复核）
python3 -B scripts/live_probe.py --mode roundtrip --host antigravity --target codex
```

- 产品需求与验收文档：[docs/PRD-v3-universal-mesh.md](docs/PRD-v3-universal-mesh.md)
- 历史版本归档：原 v1 网页工单台与 9 角色编排系统（含 718 项回归）完整封存于 `archive/v1-workbench` 分支。
- 许可证：[MIT](LICENSE)
