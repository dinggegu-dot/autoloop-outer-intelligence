# 目标漫游局 · Autoloop 工作台

Autoloop 是一个在本机运行的任务工作台，融合 **DeepSeek SuperAgent 自治拆包思想**与 **Google Antigravity (AGY) SDK** 原生编排能力。你在统一单壳层桌面工作台写下想要的结果，外层 `Super-Router` 先静默查明本地背景并把复杂确认压缩成一张一键批量决策板，随后按无冲突写入域横向并行派工、同步并跑影子取证验收；手机端可通过飞书点选回复决策板、补充材料与查看进度（扩大权限与默认小队配置留在桌面工作台确认）。

[工单怎么跑](#从目标到交付) · [四核 Agent 设计](#agy-sdk-四核-superagent-功能设计) · [复杂确认与并发对比](#复杂确认漏斗与并发决策断面对比) · [Super-Router 调度](#router-层怎么调度与拆包) · [横向并行提速](#执行层怎么做得又快又稳) · [全景架构](#全景架构与审计闭环) · [Agent 小队](#agent-小队) · [使用效果](#使用效果) · [本机预览](#本机预览)

## 从目标到交付

从「＋ 新建工单」直接套用快捷模板或「按同配置再来一单」，挂载本机只读参考文件/目录并确认发送许可。外层 `Super-Router` 先用 10 秒静默侦察补齐背景，再通过五步确认漏斗和按需 20 秒并发对比生成一张批量决策板；点一下「全部按推荐方案直接开工」后，内层按写入域横向真并行一次落盘、同步并跑影子取证验真，交付提供多版本 Diff 高亮、L1 假设账本与开发单 PR 审计入口。[AGY SuperAgent 架构说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/171146ea4fb46761d3920ca2cb869c742e91061b/docs/architecture/agy-superagent-v3.md) · [工单分工、订阅和验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/171146ea4fb46761d3920ca2cb869c742e91061b/docs/product/router-ticket-teams.md)

![Autoloop 工单在 AGY SuperAgent 四核编排下从模板建单、批量决策板、横向并行 ‖ 影子验真到 Diff 交付与旁路复盘的完整流程](docs/assets/autoloop-workflow.svg)

## AGY SDK 四核 SuperAgent 功能设计

去掉旧版传声筒式串行角色，整个多 Agent 系统收敛为 **4 个职责正交、互不拖慢主链路的精锐 Agent**，底层由确定性 SQLite 账本与 **L0 / L1 / L2 三级伞形授权**死守权限与隐私红线：

![基于 Google Antigravity SDK 的四个核心 Agent 功能与安全策略设计：Super-Router、Capability Worker、Shadow Verifier 与 Out-of-Band Steward](docs/assets/autoloop-superagent-four-agents.svg)

## 复杂确认漏斗与并发决策断面对比

针对复杂任务“确认太碎太多”和旧对比方案“串行写两遍初稿导致耗时暴涨”两大痛点，新方案把确认与对比融为一体：先静默查明事实，再按改错代价分三桶（L0 自动默认 / L1 假设账本 / L2 单轮 ≤ 4 题承重墙分叉）；仅对路线分歧用 `asyncio.gather` 并发跑 20 秒正反决策断面（≤ 400 字），共识自动吸收避坑点直走，真分歧提炼 ≤ 3 条核心差异挂进批量决策板供一键点选；高主观盲评保留为双 worktree 真并行专项通道（耗时 `2x → 1x`）。

![五步复杂任务前置确认漏斗与三档精准并发决策断面对比架构图](docs/assets/autoloop-confirmation-contrast.svg)

## Router 层怎么调度与拆包

`Super-Router` 登记工单、读取近 30 天小队统计自动选路，并按互不重叠写入路径横向拆分并行工作包（DAG）；通过 AGY SDK `@hooks.post_tool_call` 与 `@hooks.on_interaction` 原生桥接 SSE 实时进度流和桌面/飞书一键决策板。执行途中若某一分支命中 L2 高风险门禁，只暂停该分支弹 1 题快选卡，兄弟分支与其他工单照常并行推进。

![Super-Router 横向并行拆包、双端一键决策板与单分支非阻塞 L2 门禁调度图](docs/assets/autoloop-router.svg)

## 执行层怎么做得又快又稳

废除旧版 7～9 轮串行委员会与“初稿 + 重写”双重落盘，把多 Agent 用在“横向并行写活 + 影子同步预热”。常规任务串行深度压缩为 **2 步**（耗时约单 Agent 的 `1.1～1.2x`）；多模块复杂任务在各自独立 worktree 真并行，整体耗时甚至低于单 Agent 串行；影子取证抓到实锤缺陷时仅靶向重跑受损工作包，不连坐已通过分支。

![执行层新旧串行深度对比及横向并行 Worker ‖ 影子取证 Verifier 零等待合流验收架构图](docs/assets/autoloop-execution.svg)

## 全景架构与审计闭环

下图把外层 `Super-Router`、内层横向并行执行 ‖ 影子取证、旁路 0 秒阻塞的 `Steward` 管家（异常自愈、PR 审计分流、高频退回规则沉淀），以及开发工单「本地回归与隐私检查 → 推送分支与 PR → 发起 Codex 集中审计 → 管家分流快修 → 合并发布」的完整闭环画在同一张全景图里。

![Autoloop × AGY SuperAgent 四层全景架构与开发工单 Codex 集中审计闭环图](docs/assets/router-ticket-teams.svg)

## Agent 小队

在左侧「Agent 小队」为五个角色分别选择 Codex 或 Google Antigravity、模型与推理强度，保存后持久化到本机工作台服务端并跨浏览器自动同步；同页内置**近 30 天小队效果复盘看板**以及 **AGY SuperAgent 运行状态与旁路管家建议**（自动提炼高频退回规则与更优模型路由，经本人采纳才生效）。

![Agent 小队设置，五个角色附职责说明分行选择 Agent、模型与推理强度，顶部标记本机已同步跨浏览器通用](docs/assets/autoloop-agent-team.png)

[角色配置说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/171146ea4fb46761d3920ca2cb869c742e91061b/docs/product/router-ticket-teams.md#角色与替换) · [AGY SuperAgent 源码包](https://github.com/dinggegu-dot/autoloop-outer-intelligence/tree/171146ea4fb46761d3920ca2cb869c742e91061b/%E7%BD%91%E9%A1%B5%E5%B7%A5%E4%BD%9C%E5%8F%B0/superagent/agy_sdk)

## 使用效果

前端已收敛为统一 ES Module 架构，将首页汇总条、待办队列、筛选、团队工单簿、前置批量决策板、SSE 实时进度条、v1/v2 多版本 Diff 与原文引用退回、快捷模板、本机只读参考以及开发工单 PR 审计卡整合在同一个单壳层界面中。

![新版单壳层工作台实拍，上半部分为首页汇总条、筛选与待我决定队列，下半部分为同页展开的团队工单簿与已验交付详情](docs/assets/autoloop-workbench.png)

## 本机预览

可运行的 V2/AGY 源码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 后，可以在临时目录打开网页预览；如需启用实时 AGY SDK 多 Agent 运行，请按 [AGY SuperAgent 架构说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/171146ea4fb46761d3920ca2cb869c742e91061b/docs/architecture/agy-superagent-v3.md) 在独立 Python 3.12 虚拟环境安装 `requirements-agy.txt`。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览预览。[试点启动](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/171146ea4fb46761d3920ca2cb869c742e91061b/docs/operations/pilot.md) · [正式升级与回退](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/171146ea4fb46761d3920ca2cb869c742e91061b/docs/operations/formal-outer-canary.md) · [展示图片核对](docs/showcase-verification.md) · [历史两层说明](docs/architecture/workbench-two-layer.md) · [配套 AFR 项目介绍](https://github.com/dinggegu-dot/atom-flow-research-public)
