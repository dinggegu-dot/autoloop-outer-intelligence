# 目标漫游局 · Autoloop 工作台

在统一单壳层桌面工作台交代一件事，Router 为它安排独立团队。建单支持快捷模板、同配置复建与本机只读参考文件/目录；以后补资料、结构化点选澄清、实时查看进度、比对多版本 Diff 与退回批注、签收和续办，都在同一张原单内联展开；多件事可以并行，默认小队分工跨浏览器自动同步并自带近 30 天效果复盘看板。

[工单怎么跑](#从目标到交付) · [两层分工](#两层怎么分工) · [Router 层](#router-层怎么安排工单) · [执行层](#执行层怎么把工单做完) · [协同全景](#两层协同全景) · [Agent 小队](#agent-小队) · [使用效果](#使用效果) · [正式工作台怎么用](#正式工作台怎么用) · [本机浏览源码](#本机浏览源码)

## 从目标到交付

从「＋ 新建工单」直接套用快捷模板或「按同配置再来一单」，按单挂载本机只读参考文件/目录并核对发送许可。团队先整理可交付成果与验收标准，缺项通过网页与飞书双端结构化点选卡澄清；批准后通过 SSE 实时推送进度，简单任务直做自测，复杂任务先比方案再落地，最终外层独立验收、提供 v1/v2 Diff 对比与原文引用退回，开发工单推送 GitHub 后可直接发起 Codex 集中审计。[工单分工、订阅和验收](docs/product/router-ticket-teams.md)

![Autoloop 工单从模板建单、SSE 实时进度、制作复验到多版本 Diff 验收、PR 审计与同单续办的完整流程](docs/assets/autoloop-workflow.svg)

## 两层怎么分工

Autoloop 外层负责工单边界、本机只读参考授权、SSE 实时进度、独立验收、多版本 Diff 退回与 30 天小队复盘；内层工单小队只接手当前派工，按角色调用 Codex 或 Google Antigravity 完成方案、实现、隔离沙箱受控自测和实物复验。

![Router 与工单小队两层分工，涵盖模板与只读参考建单、SSE 实时流、独立验收、小错快修与 30 天复盘](docs/assets/autoloop-two-layers.svg)

## Router 层怎么安排工单

Router 登记工单、绑定默认小队与外发许可，通过 SSE 实时推送当前角色与阶段耗时；桌面和飞书双端的点选答复与补充材料沿工单订阅直达对应原单。等待你拍板时自动让出执行名额给其他已批准工单，互不串单、互不阻塞。

![Router 安排多张工单，支持快捷模板、本机只读参考、SSE 实时进度推送、双端结构化澄清点选与空闲名额调度](docs/assets/autoloop-router.svg)

## 执行层怎么把工单做完

简单任务由执行者直接制作并自测（支持单步承接完整多条验收标准，Antigravity 在隔离沙箱白名单下可执行受控验证）；有实质取舍时沿四泳道独立提案、比选、审稿与复验。单步可自定位的局部失败优先限次直退执行者**小错快修**，不惊动外层协调；仅跨阶段回归、超预算或范围冲突时升格外层协调或交回拍板。

![执行层的简单直做与复杂四泳道比选路线，含单步局部小错快修、Antigravity 隔离沙箱受控自测与多版本 Diff 独立验收](docs/assets/autoloop-execution.svg)

## 两层协同全景

下图汇总了外层 Router 调度、简单/复杂任务分流、内层四泳道审稿与局部小错快修，以及开发工单「本地回归与隐私检查 → 推送分支与 PR → 发起 Codex 集中审计 → 修复复验 → 合并发布」的完整闭环。

![Autoloop 两层协同全景与开发工单推送后 Codex 集中审计流程](docs/assets/router-ticket-teams.svg)

## Agent 小队

在左侧「Agent 小队」为 5 个角色分别选择 Codex 或 Google Antigravity、模型和推理强度，保存后持久化到本机工作台服务端并跨浏览器自动同步；同页展示近 30 天按模型组合汇总的一次通过率、平均耗时、返修次数与 token 用量，方便按数据调优分工。

![Agent 小队设置，五个角色附职责说明分行选择 Agent、模型与推理强度，顶部标记本机已同步跨浏览器通用](docs/assets/autoloop-agent-team.png)

## 使用效果

前端已收敛为统一 ES Module 架构（告别脚本字符串拼接），将首页汇总条、待办队列、筛选、团队工单簿和团队原单详情整合在同一个单壳层界面中，并内建 SSE 实时进度条、v1/v2 多版本 Diff 与原文引用退回、快捷模板与本机只读参考、开发工单 PR 与 Codex 审计卡。

![新版单壳层工作台实拍，上半部分为首页汇总条、筛选与待我决定队列，下半部分为同页展开的团队工单簿与已验交付详情](docs/assets/autoloop-workbench.png)

## 正式工作台怎么用

| 想做什么 | 到哪里操作 | 能核对什么 |
| --- | --- | --- |
| 提交目标与参考资料 | 首页「＋ 新建工单」可选快捷模板或「按同配置再来一单」，挂载本机只读文件/目录并确认发送许可后登记 | 原话、小队摘要、只读参考列表、可交付成果、验收条件与批准预算 |
| 配置小队与复盘效果 | 左侧「Agent 小队」为 5 个角色分别选择 Codex 或 Google Antigravity 与模型强度，并查看近 30 天统计面板 | 跨浏览器自动同步的默认分工、开放型号目录，以及各组合一次通过率、耗时与返修统计 |
| 处理要你决定的事 | 首页顶部汇总条与「待我决定」队列，支持标题/工单号即时筛选；网页与飞书均支持结构化澄清点选 | 普通工单和团队工单的等待原因、下一步，点开直接同页展开原单 |
| 看实时进度、方案与快修 | 同页展开原单「进度」与左侧「团队工单簿」；SSE 实时刷新当前角色、耗时与最新检查 | 双方方案、顾问意见、给执行者的清单、局部小错快修记录与复验回执 |
| 看系统为什么升格协调 | 原单「决定与记录」展开「角色、工具与派工记录」 | 目标协调读过哪些本单证据、要修哪一步、保留什么、接下来复验什么 |
| Diff 对比、退回与 PR 审计 | 原单「成果与验收」 | v1/v2 文本差异高亮、勾选或引用原文退回批注、机器检查、SHA-256 归档、开发单分支/PR 状态与一键发起 Codex 集中审计 |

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
