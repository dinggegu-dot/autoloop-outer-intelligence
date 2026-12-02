# 目标漫游局 · Autoloop 工作台

在桌面工作台交代一件事，Router 为它安排独立团队。建单可套用快捷模板、沿用已有配置或选取本机只读参考摘录。补资料、点选澄清、查看进度、对比成果、退回批注、签收和续办都在同一张原单办理。多件事可以并行，默认小队分工跨浏览器同步，并可查看近 30 天复盘数据。

[工单怎么跑](#从目标到交付) · [两层分工](#两层怎么分工) · [Router 层](#router-层怎么安排工单) · [执行层](#执行层怎么把工单做完) · [协同全景](#两层协同全景) · [Agent 小队](#agent-小队) · [使用效果](#使用效果) · [正式工作台怎么用](#正式工作台怎么用) · [本机浏览源码](#本机浏览源码)

## 从目标到交付

从「＋ 新建工单」可套用快捷模板，也可从已有工单的详情点「按同配置再来一单」。可预览并选用本机只读参考摘录，原件留在本机，发送摘录给模型须经本单授权。团队先整理成果与验收标准，缺项在工作台原单点选澄清，飞书卡片提示回工作台确认。批准后，简单任务直做自测，复杂任务先比方案再实施。外层独立验收后，可对已开放的文本版本做 v1/v2 Diff 对比或引用原文退回。开发工单经授权推送 GitHub 后，可从原单打开 PR 或复制指令到 Codex 发起集中审计。[工单分工、订阅和验收](docs/product/router-ticket-teams.md)

![Autoloop 工单从模板建单、SSE 实时进度、制作复验到多版本 Diff 验收、PR 审计与同单续办的完整流程](docs/assets/autoloop-workflow.svg)

## 两层怎么分工

Autoloop 外层负责工单边界、本机只读参考授权、SSE 实时进度、独立验收、多版本 Diff 退回与 30 天小队复盘；内层工单小队只接手当前派工，按角色调用 Codex 或 Google Antigravity 完成方案、实现、隔离沙箱受控自测和实物复验。

![Router 与工单小队两层分工，涵盖模板与只读参考建单、SSE 实时流、独立验收、小错快修与 30 天复盘](docs/assets/autoloop-two-layers.svg)

## Router 层怎么安排工单

Router 登记工单、绑定默认小队与发送许可。收到 SSE 变更通知后，工作台刷新原单的进度，断线时用轮询接续。补充材料沿工单订阅回到原单。等待你拍板时自动让出执行名额给其他已批准工单。

![Router 安排多张工单，支持快捷模板、本机只读参考、SSE 进度刷新、飞书澄清提醒与空闲名额调度](docs/assets/autoloop-router.svg)

## 执行层怎么把工单做完

简单任务由执行者直接制作并自测，一步可承接多条验收标准。Antigravity 在受支持的隔离沙箱中可执行白名单自测。有实质取舍时，由你与负责人、只读顾问和执行者分别参与比选、审稿与复验。满足条件的单步确定性失败可由执行者限次**小错快修**，超出局部修复条件时进入外层协调。

![执行层的简单直做与复杂四泳道比选路线，含单步局部小错快修、Antigravity 隔离沙箱受控自测与多版本 Diff 独立验收](docs/assets/autoloop-execution.svg)

## 两层协同全景

下图汇总 Router 调度、简单与复杂任务分流、团队审稿和局部快修，以及开发工单从本地检查、授权推送到 Codex 审计和修复复验的过程。合并与发布须另获授权。

![Autoloop 两层协同全景与开发工单推送后 Codex 集中审计流程](docs/assets/router-ticket-teams.svg)

## Agent 小队

在左侧「Agent 小队」为 5 个角色分别选择 Codex 或 Google Antigravity、模型和推理强度，保存后持久化到本机工作台服务端并跨浏览器自动同步；同页展示近 30 天按模型组合汇总的一次通过率、平均耗时、返修次数与 token 用量，方便按数据调优分工。

![Agent 小队设置，五个角色附职责说明分行选择 Agent、模型与推理强度，顶部标记本机已同步跨浏览器通用](docs/assets/autoloop-agent-team.png)

## 使用效果

工单界面共用 ES Module，将首页汇总条、待办队列、筛选、团队工单簿和原单详情整合在同一个单壳层。原单提供进度、成果版本对比、原文引用退回和开发工单 PR 回执。下图为 PR #55 留存的合成工单界面示例。[展示图与验证记录](docs/showcase-verification.md)

![新版单壳层工作台实拍，上半部分为首页汇总条、筛选与待我决定队列，下半部分为同页展开的团队工单簿与已验交付详情](docs/assets/autoloop-workbench.png)

## 正式工作台怎么用

| 想做什么 | 到哪里操作 | 能核对什么 |
| --- | --- | --- |
| 提交目标与参考资料 | 新建工单可套用快捷模板，已有工单详情可按同配置复建。选取只读摘录并确认发送许可后提交 | 原话、小队摘要、只读参考列表、可交付成果、验收条件与批准预算 |
| 配置小队与复盘效果 | 左侧「Agent 小队」为 5 个角色分别选择 Codex 或 Google Antigravity 与模型强度，并查看近 30 天统计面板 | 跨浏览器自动同步的默认分工、开放型号目录，以及各组合一次通过率、耗时与返修统计 |
| 处理要你决定的事 | 从「待我决定」打开原单，在工作台确认团队澄清选项和发送许可。飞书卡片提供待办提醒 | 普通工单和团队工单的等待原因、下一步 |
| 看实时进度、方案与快修 | 同页展开原单「进度」与左侧「团队工单簿」。SSE 通知后刷新进度 | 阶段耗时、已公开的角色与方案、快修记录与复验回执 |
| 看系统为什么升格协调 | 原单「决定与记录」展开「角色、工具与派工记录」 | 目标协调读过哪些本单证据、要修哪一步、保留什么、接下来复验什么 |
| Diff 对比、退回与 PR 审计 | 原单「成果与验收」 | 已开放版本的 v1/v2 文本差异、原文退回批注、机器检查、SHA-256 归档、分支与 PR 回执，以及可复制的 Codex 审计指令 |

## 历史基线与证据

2026-11-25 正式基线（`903fb0c`）的逐环节实现与隔离验收证据保留在历史说明页与证据目录中；飞书工单接续、DSH 隔离实验和 AFR 研究交接各有对应验证记录。[历史两层说明与边界](docs/architecture/workbench-two-layer.md#d3-运行方式和其他入口) · [AFR 研究交接记录](docs/testing/afr-integration.md) · [连续续办试验](docs/testing/continuous-ticket-work.md) · [正式工作台合成试单](evidence/goal-team/router-8765-contact.json) · [配套知识库 AFR](https://github.com/dinggegu-dot/atom-flow-research-public)

## 本机浏览源码

可运行的 V2 代码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 时，可用独立临时目录打开网页预览。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览候选界面。正式团队入口、模型执行、Worker 和飞书桥按各自手册配置。[试点启动](docs/operations/pilot.md) · [正式升级与回退](docs/operations/formal-outer-canary.md) · [回归入口](scripts/check.py) · [长期架构与验收边界](docs/architecture/architecture-alignment.md)
