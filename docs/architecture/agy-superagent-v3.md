# Autoloop × AGY SDK 四核 SuperAgent 架构说明

本次升级把 DeepSeek SuperAgent 的「外层伞形自治 + 横向无冲突拆包」思想，与 **Google Antigravity (AGY) SDK（`google-antigravity`）** 的原生策略、预算熔断、结构化输出和生命周期钩子深度融合，核心解决两个长期痛点：

1. **多 Agent 执行耗时暴涨**：废除旧版 7～9 轮串行开会与“负责人写初稿 → 执行者重写”双重落盘，切换为 **「横向无冲突并行 Worker ‖ 同步预热影子取证 Verifier」**，串行深度压缩为 **2 步**。
2. **复杂任务确认繁琐与对比方案过重**：引入 **「五步前置确认漏斗 + 20 秒并发决策断面对比」**，静默自查先消化 60% 事实，可逆项默认先行，仅把 ≤ 4 个承重墙级分叉打成一张桌面/飞书一致的批量决策板，支持一键「全部按推荐方案直接开工」。

## 四个核心 Agent 与代码映射

| Agent | 源码入口 | 核心职责 | AGY SDK 原生能力 |
| --- | --- | --- | --- |
| **1. Super-Router（自治评估与拆包）** | `网页工作台/superagent/agy_sdk/confirmation_funnel.py`、`recon.py`、`spec_contrast.py` | 静默侦察背景、五步确认漏斗、20 秒正反并发对比、无冲突横向拆包 DAG | `LocalAgentConfig(agent_behavior=INTERACTIVE, response_schema=...)`、`SubagentConfig`、`@hooks.on_interaction` |
| **2. Capability Worker（1..N 并行执行）** | `网页工作台/superagent/agy_sdk/agents.py`、`policies.py` | 独占 worktree 与写入路径前缀，一次性落盘并在 OS 隔离沙箱内自测 | `policy.deny_all()` + `policy.workspace_only()` + `RunCommandConfig(enable_sandbox=True)` + `BudgetConfig` |
| **3. Shadow Verifier（影子取证验收）** | `网页工作台/superagent/agy_sdk/agents.py`、`hooks_bridge.py` | 与执行者同一秒并行预热用例，成品落盘 0 等待核验脚本/视觉/Diff，精准定位责任包快修 | 只读策略 + `@hooks.stop` 证据门禁 + `response_schema=ShadowVerifyModel` |
| **4. Steward（旁路异步管家）** | `网页工作台/superagent/agy_sdk/agents.py` | 100% 跑在主交付链路之外：巡检卡死、分流 PR 审计意见、沉淀高频退回批注为候选规则 | `@hooks.on_tool_error` + `StewardAnalyzer`（仅经本人采纳才生效） |

## 确定性红线（绝不交给 Agent 放行）

- **L0 全自动免打扰**：授权目录只读侦察、独占 worktree 编码与 OS 沙箱自测、单步快修、共识合并。
- **L1 乐观默认 + 假设账本**：中低风险细节按默认先行并记入 `assumption_log`，交付时在 Diff 旁置顶高亮供复核。
- **L2 强制人工门禁**：破坏性命令、越权目录、新增外发接收方、超预算、合并 `main`，由 `policies.py` 强制冻结单分支等你拍板（兄弟分支照常并行跑完）。

## 本机启用真实 AGY SDK 运行

核心回归与离线编排在系统 Python 3.9 可直接运行；如需连接实时 AGY SDK 运行多 Agent，建议在独立 Python 3.11 / 3.12 虚拟环境安装依赖：

~~~sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-agy.txt
~~~

支持三种鉴权/运行方式（凭据仅留本机，严禁提交进仓库）：

1. **Gemini API Key（默认推荐）**：前往 <https://aistudio.google.com/app/api-keys> 获取 Key，设置本机环境变量 `GEMINI_API_KEY`（或写入已被 `.gitignore` 忽略的本机 `.env`）。
2. **Gemini Enterprise Agent Platform（原 Vertex AI）**：Express Mode 配置 `vertex=True` 与 API Key；Standard Mode 本机执行 `gcloud auth application-default login` 后配置 `project` 与 `location`。
3. **本机离线模型（隐私不出本机）**：通过 `LiteRTAgentConfig`（如本机 Gemma 4 26B）或 `LocalOpenAIAgentConfig`（如本机 Ollama / LM Studio）运行。
