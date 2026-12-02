# 目标漫游局 · Autoloop 工作台

Autoloop 是一个在本机运行的任务工作台。你在统一单壳层桌面工作台写下想要的结果，Router 会把工单交给这张单的独立小队，默认使用 Codex，并支持按角色搭配 Google Antigravity；手机端可通过飞书补充材料、点选回复澄清卡、查看进度与接续原单（涉及模型外发许可与默认小队配置在桌面工作台确认）。

Autoloop 的目标是形成一套能持续改进的工作流程，让不同 Coding Agent 发挥各自的强项。负责人整合方案、实现和复核意见，产出一份可按本轮标准验收的成果。每轮的取舍、多版本 Diff 对比、验收记录和近 30 天小队复盘数据都留在本机，方便同单续改，也为下一次调整分工留下依据。

[工单怎么跑](#从目标到交付) · [两层分工](#两层怎么分工) · [Router 层](#router-层怎么安排工单) · [执行层](#执行层怎么把工单做完) · [协同全景](#两层协同全景) · [Agent 小队](#agent-小队) · [使用效果](#使用效果) · [本机预览](#本机预览)

## 从目标到交付

从「＋ 新建工单」可直接套用**快捷模板**或「按同配置再来一单」，挂载**本机只读参考文件/目录**（原件留本机，按单明示授权边界），并自动带出跨浏览器同步的默认小队分工。团队先整理出可交付成果与验收标准，缺项通过桌面与飞书双端结构化点选卡澄清；批准后通过 **SSE 实时进度流**展示当前角色、阶段耗时与最新检查。简单步骤直做并自测；复杂步骤由负责人和只读顾问各提方案、出稿审稿，需要你定方向时在同页原单边看稿边选。

![Autoloop 工单从模板建单、SSE 实时进度、制作复验到多版本 Diff 验收、PR 审计与同单续办的完整流程](docs/assets/autoloop-workflow.svg)

外层按本轮批准的标准独立验收实际候选，原单支持 **v1/v2 多版本 Diff 对比**以及勾选或引用原文片段直接退回返修。开发类工单在本地回归与隐私检查通过并推送 GitHub 后，原单直接呈现分支、SHA、PR 状态和一键发起 Codex 集中审计的入口。下一轮可直接基于最新交付版续改，已签收的历史版本始终可按 SHA-256 核验下载。[工单流程与续办](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/product/router-ticket-teams.md)

## 两层怎么分工

Autoloop 外层负责工单边界、本机只读参考授权、SSE 实时进度、独立验收、Diff 退回与 30 天小队效果复盘；内层工单小队只接手当前派工，按角色调用 Codex 或 Google Antigravity 完成方案、实现、隔离沙箱受控自测和实物复验。

![Router 与工单小队两层分工，涵盖模板与只读参考建单、SSE 实时流、独立验收、小错快修与 30 天复盘](docs/assets/autoloop-two-layers.svg)

## Router 层怎么安排工单

Router 登记工单、绑定默认小队、只读参考文件与外发许可，并统一调度执行名额。团队工单接入 **SSE 实时进度流**，替代旧版 5 秒轮询；桌面和飞书双端都支持结构化澄清点选，后续补充、选择与退回批注沿工单订阅精准送回对应团队。一张单等你拍板时，会自动让出执行名额给其他已批准的工单，互不串单、互不阻塞。

![Router 安排多张工单，支持快捷模板、本机只读参考、SSE 实时进度推送、双端结构化澄清点选与空闲名额调度](docs/assets/autoloop-router.svg)

## 执行层怎么把工单做完

工单小队接手本轮派工，每个角色可按本机默认或本单设置自由搭配 Codex 与 Google Antigravity（Antigravity 支持在隔离沙箱白名单内执行受控自测）。做法清楚时，执行者直接制作、自测并交回外层验收；有实质取舍时，沿「你、负责人、只读顾问、执行者」四条泳道独立提案、比选、审稿与复验。单步可自定位的局部失败优先限次直退执行者**小错快修**，不事事惊动外层协调；仅跨阶段回归、超预算或范围冲突时才升格外层协调或交回你拍板。

![执行层的简单直做与复杂四泳道比选路线，含单步局部小错快修、Antigravity 隔离沙箱受控自测与多版本 Diff 独立验收](docs/assets/autoloop-execution.svg)

## 两层协同全景

下图把 Router 调度、简单/复杂任务分流、内层四泳道审稿与局部小错快修，以及开发工单「本地回归与隐私检查 → 推送分支与 PR → 发起 Codex 集中审计 → 修复复验 → 合并发布」的完整链路画在同一张总览图里。

![Autoloop 两层协同全景与开发工单推送后 Codex 集中审计流程](docs/assets/router-ticket-teams.svg)

## Agent 小队

在「Agent 小队」可以为五个角色分别选择 Agent、模型和推理强度。保存后会**持久化到本机工作台服务端并跨浏览器自动同步**，新建团队工单自动沿用这份分工，也可以在建单弹窗里仅针对当前工单临时微调；同页内置**近 30 天小队效果复盘看板**（按模型组合统计一次通过率、平均耗时、返修次数与 token 用量），调整分工有据可查。

- **Codex** 是普通工单和团队工单的系统默认。可选 GPT‑6.2 Astra、GPT‑6.2 Sol 和 GPT‑6.1 Terra。小队里，负责人、执行者和复核者默认用 Sol，两类顾问默认用 Astra。
- **Google Antigravity** 可按角色选用。工作台按 Ultra 模型目录展示，并根据本机账号开放的模型和推理强度提供选择，暂不可用的型号会置灰；在隔离沙箱下已放开受控验证命令白名单。

下图截取自统一单壳层工作台的「Agent 小队」配置面板（服务端已同步状态），示例中执行者选用了 Google Antigravity。

![Agent 小队设置，五个角色附职责说明分行选择 Agent、模型与推理强度，顶部标记本机已同步跨浏览器通用](docs/assets/autoloop-agent-team.png)

[角色配置说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/product/router-ticket-teams.md#角色与替换) · [最新源码与验收（PR #57）](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57)

## 使用效果

新版工作台已摆脱脚本拼接，收敛到统一 ES Module 前端，将首页待办、实时汇总计数、标题/工单号筛选、团队工单簿和团队原单详情整合在**同一个单壳层界面**中。顶部实时汇总「待我决定」「团队推进中」「团队已交付」三类状态；点开**团队工单**直接在同页展开左侧工单簿与右侧四步流程详情，原单同时提供 SSE 实时进度条、v1/v2 多版本 Diff 与原文引用退回、快捷模板与本机只读参考以及开发单 PR 审计卡片（普通工单仍在首页展开各自的普通原单视图）。

下图是 Chrome 中的单壳层工作台界面实拍，使用隔离环境的纯合成工单（省略第三方装饰图）。

![新版单壳层工作台实拍，上半部分为首页汇总条、筛选与待我决定队列，下半部分为同页展开的团队工单簿与已验交付详情](docs/assets/autoloop-workbench.png)

真实模型隔离试验中，一张合成读书会工单在签收后连续续办两轮，三版文件均从同一张单下载并逐份核对了归档摘要；正式本机工作台也用合成试单验过同单补资料、签收和下载。[连续续办试验](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/testing/continuous-ticket-work.md) · [正式工作台合成试单](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/router-8765-contact.json)

## 本机预览

可运行的 V2 源码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 后，可以在临时目录打开网页预览。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览预览。完整团队运行按手册配置。[试点启动](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/operations/pilot.md) · [正式升级与回退](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/operations/formal-outer-canary.md) · [设计与运行边界](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/architecture/architecture-alignment.md)

配套的 AFR 可以在本机收录和整理研究材料，并用 Obsidian 阅读。[AFR 项目介绍](https://github.com/dinggegu-dot/atom-flow-research-public)
