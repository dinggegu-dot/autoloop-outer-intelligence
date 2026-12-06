# 目标漫游局 · Autoloop 工作台

Autoloop 是一个在本机运行的多 Agent 任务工作台，现已实现 **Codex CLI 与 Google Antigravity CLI（`agy`）双引擎平权驱动、免独立 API Key**。你可以提交目标和本机只读参考，按所选软件厂商确认发送许可，在原单预览前置决策板并批准执行，再核对成果和版本差异。飞书负责提醒，收到消息后回到工作台处理原单。

[工单怎么跑](#从目标到交付) · [四核双 CLI 架构](#双-cli-四核-superagent-架构) · [复杂确认](#复杂确认与决策断面对比) · [Router 调度](#router-层怎么规划与拆包) · [双 CLI 执行](#双-cli-平权执行与影子核验) · [全景架构](#全景架构与审计闭环) · [Agent 中枢](#agent-中枢) · [使用效果](#使用效果) · [本机预览](#本机预览)

## 从目标到交付

从「＋ 新建工单」套用快捷模板或「按同配置再来一单」，按需添加本机只读参考，并按本单实际选用的软件厂商确认发送许可（纯 Antigravity 工单仅向 Google Antigravity 申请许可且零调用 Codex）。工单进入澄清后，可在桌面原单预览批量决策板，把确认结果填入本单澄清。核对内容并明确同意本次澄清送入模型后，再提交澄清。后续执行需要另行批准。成果可在原单核对版本差异、引用退回或打开开发单 PR 审计入口。[双 CLI 平权架构说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/docs/architecture/agy-superagent-v3.md) · [工单分工、订阅和验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/docs/product/router-ticket-teams.md)

![桌面原单从本机决策板预览、按厂商许可与另行批准到双 CLI 平权执行和版本验收](docs/assets/autoloop-workflow.svg)

## 双 CLI 四核 SuperAgent 架构

一套四核 Agent 通过统一驱动契约 `RuntimeDriver` 平权调用本机已登录的 **Codex CLI / App Server** 与 **Google Antigravity CLI（`agy`）**，覆盖 `structured-only`、`workspace-ro`、`workspace-rw` 三种对等模式。AGY 驱动默认核验 Apple Developer ID `EQHXZ8M8AV` 代码签名，采用 S2 单层 Seatbelt 全局默认禁写并精确放行当前工作区与 staging，封禁敏感个人目录与本地服务端口。工作包申报独占写域，超 200 文件 Git 仓库自动切换隔离 `git worktree`。

![双 CLI 平权四核 SuperAgent 架构及桌面原单授权边界](docs/assets/autoloop-superagent-four-agents.svg)

## 复杂确认与决策断面对比

桌面原单的本机预览将信息分成 L0 默认项、L1 假设和 L2 关键问题。每轮最多 4 题、最多 2 轮，可选择推荐答案或逐项修改。决策板使用本机规则和固定对比示例。在线决策断面支持双 CLI 结构化推演，调用须按实际厂商取得本次模型输入授权。正式盲评按原单锁票规则进行。

![本机确认漏斗、澄清送模许可与双 CLI 在线断面对比边界](docs/assets/autoloop-confirmation-contrast.svg)

## Router 层怎么规划与拆包

桌面原单的决策板列出工作包和各自的写入路径。编排层校验无环依赖、并行写域冲突与 Profile v7 模型快照，大仓库自动通过隔离 `git worktree` 并行推进，单分支暂停仅阻塞其后继。飞书提醒返回原单，原单提交澄清和批准执行。

![桌面本机规划、飞书提醒与双 CLI 工作包 DAG 调度](docs/assets/autoloop-router.svg)

## 双 CLI 平权执行与影子核验

`CodexDriver` 与 `AgyDriver` 共享统一执行契约：就绪工作包在各自隔离工作区或 `git worktree` 中原生多轮读改代码并运行白名单单测，宿主将并行改动合并至核验副本后交由只读沙箱 `Shadow Verifier` 开展独立或跨厂商交叉复核（例如 Antigravity 编码 + Codex 复核），并输出带文件 SHA-256 的结构化读证。耗时取决于任务复杂度、依赖与模型响应。正式工单的版本 Diff、快修回执和人工验收继续在原单查看。

![双 CLI 平权执行、独占 worktree 与影子交叉核验](docs/assets/autoloop-execution.svg)

## 全景架构与审计闭环

下图给出桌面原单与动态厂商许可、飞书提醒、双 CLI 平权执行与跨厂商影子核验、旁路管家推荐路由采纳，以及开发单从本地回归、推送 PR 到集中审计的关系。是否修复、合并和发布按对应授权处理。

![Autoloop 双 CLI 全景架构与开发审计闭环](docs/assets/router-ticket-teams.svg)

<a id="agent-小队"></a>

## Agent 中枢

打开「Agent 中枢」，首屏实时显示 Codex CLI 与 Google Antigravity CLI 的在线状态、模型数与 Apple 代码签名核验结果，以及四核运行状态、旁路管家的路由优化建议（支持本人确认后点击「采纳推荐路由」「暂不处理」或「恢复显示」）和近 7、30、90 天复盘统计。展开「默认分工与模型配置」可一键切换「全 Codex」「全 Antigravity（Ultra 5x）」「跨软件混搭」预设，或按 4 大职责分组及 9 个独立角色自由微调。下图中的工单数、通过率和 Token 数来自隔离环境的合成样例。

![多 Agent 运行中枢，展示双 CLI 实时状态、四核编排、旁路管家采纳路由、近 30 天复盘与展开后的 3 套一键默认预设](docs/assets/autoloop-agent-team.png)

[打开运行中枢原图，放大查看统计表与默认分工](docs/assets/autoloop-agent-team.png)

## 使用效果

主侧栏保留工单工作台、全部工单、Agent 中枢和知识库四个入口，早期审批、日志与地图收敛至「历史归档」。下图使用隔离环境的合成工单展示三个核心场景：精简工作台队列、切换为「全 Antigravity（Ultra 5x · 免 Codex）」后的动态单厂商新建工单授权，以及同页展开的前置批量决策板与工作包依赖预览（DAG）。

![精简工作台实拍，显示 4 项主侧栏队列、纯 Antigravity 动态厂商新建工单授权与本机前置批量决策板](docs/assets/autoloop-workbench.png)

[打开工作台原图，放大查看建单授权与澄清选项](docs/assets/autoloop-workbench.png)

## 正式工作台怎么用

| 想做什么 | 到哪里操作 | 能核对什么 |
| --- | --- | --- |
| 切换引擎与预设小队 | 左侧「Agent 中枢」→「默认分工与模型配置」 | 双 CLI 在线状态、3 套一键预设、各角色引擎/模型与跨浏览器同步 |
| 提交目标与动态授权 | 首页「＋ 新建工单」，按需套用模板、挂载本机只读参考 | 原话、参考列表、当前默认小队及按实际厂商生成的发送许可 |
| 确认澄清方案 | 桌面原单「前置批量决策板」，选择后填入澄清 | 推荐项、假设、关键选项、工作包写域预览与补充说明 |
| 许可发送并批准 | 核对本单澄清送模许可，再按原单步骤批准执行 | 本次送模接收方、工作范围与预算 |
| 查看复盘与采纳建议 | 左侧「Agent 中枢」和原单「进度」 | 四核状态、旁路管家采纳路由、近 30 天各组合通过率与耗时 |
| 对比版本、退回与审计 | 原单「成果与验收」 | 版本差异、原文退回批注、归档或 PR 审计入口 |

## 本机预览

可运行源码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 后，可在临时目录打开网页预览。双 CLI 架构、Seatbelt 安全边界与离线验证入口见架构说明。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览预览。[双 CLI 平权架构说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/docs/architecture/agy-superagent-v3.md) · [试点启动](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/docs/operations/pilot.md) · [正式升级与回退](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/docs/operations/formal-outer-canary.md) · [回归入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/scripts/check.py) · [历史两层说明](docs/architecture/workbench-two-layer.md) · [展示图片核对](docs/showcase-verification.md) · [配套知识库 AFR](https://github.com/dinggegu-dot/atom-flow-research-public)
