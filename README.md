# 目标漫游局 · Autoloop 工作台

Autoloop 是一个在本机运行的任务工作台。你在统一单壳层桌面工作台写下想要的结果，Router 会把工单交给这张单的独立小队，默认使用 Codex，并支持按角色搭配 Google Antigravity；手机端可通过飞书补充材料、查看进度与接续原单（涉及模型外发许可与默认小队配置在桌面工作台确认）。

Autoloop 的目标是形成一套能持续改进的工作流程，让不同 Coding Agent 发挥各自的强项。负责人整合方案、实现和复核意见，产出一份可按本轮标准验收的成果。每轮的取舍、验收和交付版本都留在原单，方便同单续改，也为下一次调整分工留下依据。

[工单怎么跑](#从目标到交付) · [Router 层](#router-层怎么安排工单) · [执行层](#执行层怎么把工单做完) · [Agent 小队](#agent-小队) · [使用效果](#使用效果) · [本机预览](#本机预览)

## 从目标到交付

从「＋ 新建工单」写下目标，弹窗自动带出本机同步的默认小队分工并核对资料接收方与发送许可。团队先整理出可交付成果与验收标准，等你批准本轮范围。简单步骤由执行者直接制作并自测（支持单步承接完整多条验收标准）；遇到实质取舍时，负责人和只读顾问各提方案，负责人出初稿、顾问审稿，需要你定方向时在同页原单边看稿边选。

[![Autoloop 工单从接单、批准、制作和复验到归档、下载与同单续办的完整流程](docs/assets/autoloop-workflow.svg)](docs/assets/autoloop-workflow.svg)

外层按本轮批准的标准独立验收实际候选。需要本人判断时，你在原单签收或退回这一版。下一轮可以直接基于最新交付版本续改，已签收的历史版始终可下载。[工单流程与续办](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/c655a9e9249466df3b7e175a4152c4bef1431648/docs/product/router-ticket-teams.md)

## Router 层怎么安排工单

Router 登记工单、绑定默认小队与外发许可，并统一调度执行名额。工单订阅会把你从桌面原单或飞书补充的资料、选择和反馈精准送回对应团队。一张单等你拍板时，会自动让出执行名额给其他已批准的工单，互不串单、互不阻塞。

[![Router 把亲子导览手册与发布会核对单分给 A、B 两个独立小队。补给 B 的消息沿订阅回原单，A 等待时已获批的 B 有空位即可继续](docs/assets/autoloop-router.svg)](docs/assets/autoloop-router.svg)

## 执行层怎么把工单做完

工单小队接手本轮派工，每个角色可按本机默认或本单设置自由搭配 Codex 与 Google Antigravity。做法清楚时，执行者直接制作、自测并交回外层验收；有实质取舍时，沿「你、负责人、只读顾问、执行者」四条泳道独立提案、比选、审稿与本步返修，经负责人打开实物复验后再进入外层独立验收。

[![执行层的两条路线。简单任务直接做，复杂任务沿四条泳道比选、审稿、返修与复验，再交回外层独立验收](docs/assets/autoloop-execution.svg)](docs/assets/autoloop-execution.svg)

## Agent 小队

在「Agent 小队」可以为五个角色分别选择 Agent、模型和推理强度。保存后会**持久化到本机工作台服务端并跨浏览器自动同步**，新建团队工单自动沿用这份分工，也可以在建单弹窗里仅针对当前工单临时微调。

- **Codex** 是普通工单和团队工单的系统默认。可选 GPT‑6.2 Astra、GPT‑6.2 Sol 和 GPT‑6.1 Terra。小队里，负责人、执行者和复核者默认用 Sol，两类顾问默认用 Astra。
- **Google Antigravity** 可按角色选用。工作台按 Ultra 模型目录展示，并根据本机账号开放的模型和推理强度提供选择，暂不可用的型号会置灰。

下图截取自新版工作台的「Agent 小队」面板（服务端已同步状态），示例中执行者选用了 Google Antigravity。

[![Agent 小队设置。五个角色附职责说明分行选择 Agent、模型与推理强度，顶部标记本机已同步跨浏览器通用，执行者选用 Google Antigravity 与 Gemini 4 Hydrogen](docs/assets/autoloop-agent-team.png)](docs/assets/autoloop-agent-team.png)

[角色配置说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/c655a9e9249466df3b7e175a4152c4bef1431648/docs/product/router-ticket-teams.md#角色与替换) · [两层架构分工图](docs/assets/router-ticket-teams.svg) · [本次源码更新与验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/54)

## 使用效果

新版工作台将首页待办、实时汇总计数、标题/工单号筛选、团队工单簿和团队原单详情整合在**同一个单壳层界面**中。顶部实时汇总「待我决定」「团队推进中」「团队已交付」三类状态；点开**团队工单**直接在同页展开左侧工单簿与右侧四步流程详情，不再跳转到独立旧页（普通工单仍在首页展开各自的普通原单视图）。

下图是 Chrome 中的新版工作台界面实拍，使用隔离环境的纯合成工单（省略第三方装饰图）。

[![新版单壳层工作台实拍，上半部分为首页汇总条、筛选与待我决定队列，下半部分为同页展开的团队工单簿与社区读书会十月活动简报已验交付详情](docs/assets/autoloop-workbench.png)](docs/assets/autoloop-workbench.png)

真实模型隔离试验中，一张合成读书会工单在签收后连续续办两轮，三版文件均从同一张单下载并逐份核对了归档摘要；正式本机工作台也用合成试单验过同单补资料、签收和下载。[连续续办试验](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/docs/testing/continuous-ticket-work.md) · [正式工作台合成试单](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/evidence/goal-team/router-8765-contact.json)

## 本机预览

可运行的 V2 源码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 后，可以在临时目录打开网页预览。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览预览。完整团队运行按手册配置。[试点启动](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/docs/operations/pilot.md) · [正式升级与回退](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/docs/operations/formal-outer-canary.md) · [设计与运行边界](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/docs/architecture/architecture-alignment.md)

配套的 AFR 可以在本机收录和整理研究材料，并用 Obsidian 阅读。[AFR 项目介绍](https://github.com/dinggegu-dot/atom-flow-research-public)
