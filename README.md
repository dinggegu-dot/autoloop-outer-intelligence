# 目标漫游局 · Autoloop 工作台

Autoloop 是一个在本机运行的任务工作台。你可以提交目标和本机只读参考，在原单补充澄清、确认模型输入许可、批准执行，再核对成果和版本差异。飞书负责提醒，收到消息后回到工作台处理原单。Google Antigravity（AGY）四核提供可单独验证的 CLI 和 Python SDK 编排适配器，现役工单沿用工作台既有的派工与验收流程。

[工单怎么跑](#从目标到交付) · [四核 Agent 设计](#agy-sdk-四核-superagent-功能设计) · [复杂确认](#复杂确认与决策断面对比) · [Router 调度](#router-层怎么规划与拆包) · [执行适配器](#执行适配器怎么验证) · [全景架构](#全景架构与审计闭环) · [Agent 中枢](#agent-中枢) · [使用效果](#使用效果) · [本机预览](#本机预览)

## 从目标到交付

从「＋ 新建工单」套用快捷模板或「按同配置再来一单」，按需添加本机只读参考，并核对相应的发送许可。工单进入澄清后，可在桌面原单预览批量决策板，把确认结果填入本单澄清。核对内容并明确同意本次澄清送入模型后，再提交澄清。后续执行需要另行批准。成果可在原单核对版本差异、引用退回或打开开发单 PR 审计入口。[AGY SuperAgent 架构说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/docs/architecture/agy-superagent-v3.md) · [工单分工、订阅和验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/docs/product/router-ticket-teams.md)

![桌面原单从本机决策板预览、澄清许可与批准执行到版本验收，附 AGY 适配器方案](docs/assets/autoloop-workflow.svg)

## AGY SDK 四核 SuperAgent 功能设计

四个角色适配器覆盖规划、工作包、独立核验与复盘分析。本机 `agy` CLI 路径已通过合成测试。当前适配器会在启动真实 CLI 前停止。在线使用仍需验证隔离账号与出站条件，并明确许可本次模型输入。工作包申报写域，实际写入由宿主授权的执行器负责。

![AGY CLI 与 SDK 四核适配器及原单授权边界](docs/assets/autoloop-superagent-four-agents.svg)

## 复杂确认与决策断面对比

桌面原单的本机预览将信息分成 L0 默认项、L1 假设和 L2 关键问题。每轮最多 4 题、最多 2 轮，可选择推荐答案或逐项修改。决策板使用本机规则和固定对比示例。在线决策断面是单独验证的适配器，调用须有本次模型输入授权。正式盲评按原单锁票规则进行。

![本机确认漏斗、澄清送模许可与在线对比适配器边界](docs/assets/autoloop-confirmation-contrast.svg)

## Router 层怎么规划与拆包

桌面原单的决策板列出工作包和各自的写入路径。适配器的合成测试覆盖无环依赖、并行写域冲突以及单分支暂停后独立分支继续运行。飞书提醒返回原单，原单提交澄清和批准执行。

![桌面本机规划、飞书提醒与 DAG 适配器的分支暂停示例](docs/assets/autoloop-router.svg)

## 执行适配器怎么验证

测试用回调模拟工作包和影子核验，验证就绪分支可并行、核验可预热，以及暂停分支的后继等待。耗时取决于依赖、回调与运行环境。正式工单的版本 Diff、快修回执和人工验收继续在原单查看。

![AGY DAG 调度与影子核验适配器的合成执行示例](docs/assets/autoloop-execution.svg)

## 全景架构与审计闭环

下图给出桌面原单、飞书提醒、AGY 适配器，以及开发单从本地回归、推送 PR 到 Codex 集中审计的关系。是否修复、合并和发布按对应授权处理。

![Autoloop 现役工单流程、AGY 适配器与开发审计闭环](docs/assets/router-ticket-teams.svg)

<a id="agent-小队"></a>

## Agent 中枢

打开「Agent 中枢」，可以查看四个角色的状态、旁路管家的建议，并切换近 7、30 或 90 天的复盘统计。截图中的 CLI 处于离线锁定状态，工单数、通过率和 Token 数均来自隔离环境的合成样例。展开「默认分工与模型配置」可以调整五个角色的设置。

![多 Agent 运行中枢，展示四核编排状态、旁路管家建议、近 30 天小队复盘与折叠式默认分工](docs/assets/autoloop-agent-team.png)

[打开运行中枢原图，放大查看统计表](docs/assets/autoloop-agent-team.png)

## 使用效果

主侧栏有工单工作台、全部工单、Agent 中枢和知识库四个入口。早期审批、日志与地图可从「历史归档」打开。下图用合成工单展示两步操作：从「待我决定」选一张单，在原单决策板核对澄清选项。图中的「工作包依赖预览」并列显示两个工作包及各自的写入路径。

![精简工作台实拍，显示 4 项主侧栏、待我决定队列、多 Agent 工单簿与本机前置批量决策板](docs/assets/autoloop-workbench.png)

[打开工作台原图，放大查看澄清选项](docs/assets/autoloop-workbench.png)

## 正式工作台怎么用

| 想做什么 | 到哪里操作 | 能核对什么 |
| --- | --- | --- |
| 提交目标与参考资料 | 首页「＋ 新建工单」，按需套用模板、挂载本机只读参考 | 原话、参考列表、成果与验收条件 |
| 确认澄清方案 | 桌面原单「前置批量决策板」，选择后填入澄清 | 推荐项、假设、关键选项与补充说明 |
| 许可发送并批准 | 核对本单澄清送模许可，再按原单步骤批准执行 | 本次送模内容、工作范围与预算 |
| 查看中枢与配置小队 | 左侧「Agent 中枢」和原单「进度」 | 四核状态、旁路管家建议、近 30 天复盘与默认分工 |
| 对比版本、退回与审计 | 原单「成果与验收」 | 版本差异、原文退回批注、归档或 PR 审计入口 |

## 本机预览

可运行源码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 后，可在临时目录打开网页预览。SDK 配置与离线验证入口见架构说明。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览预览。[AGY SuperAgent 架构说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/docs/architecture/agy-superagent-v3.md) · [试点启动](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/docs/operations/pilot.md) · [正式升级与回退](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/docs/operations/formal-outer-canary.md) · [回归入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/scripts/check.py) · [历史两层说明](docs/architecture/workbench-two-layer.md) · [展示图片核对](docs/showcase-verification.md) · [配套知识库 AFR](https://github.com/dinggegu-dot/atom-flow-research-public)
