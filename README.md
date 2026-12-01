# 目标漫游局 · Autoloop 工作台

在统一单壳层工作台交代一件事，Router 为它安排独立团队。以后补资料、看初稿、选方向、签收和续办，都在同一张原单内联展开；多件事可以并行，默认小队分工跨浏览器自动同步。

## 工单怎样流转

[![Router 分派多张工单，每张工单由自己的多 Agent 团队完成](docs/assets/router-ticket-teams.svg)](docs/assets/router-ticket-teams.svg)

负责人先判断任务。简单工作由执行者直接制作、自测（支持单步承接本单全部多条验收标准）。有实质取舍时，负责人才请只读顾问各提一案，比较后出稿。遇到影响结果的取舍，团队在原单请你拍板。执行者修改、自测后，负责人复验，外层按本单批准的标准独立验收并归档。[工单分工、订阅和验收](docs/product/router-ticket-teams.md)

## 正式工作台怎么用

| 想做什么 | 到哪里操作 | 能核对什么 |
| --- | --- | --- |
| 提交目标 | 首页「＋ 新建工单」默认由 Router 分派团队，自动带出本机同步的默认小队并确认资料接收方许可后登记 | 原话、小队摘要、可交付成果、验收条件与批准预算 |
| 配置默认 Agent 小队 | 左侧「Agent 小队」为 5 个角色分别选择 Codex 或 Google Antigravity 与模型强度，保存到本机服务端 | 跨浏览器自动同步的默认分工，以及本机账号开放的型号目录 |
| 处理要你决定的事 | 首页顶部汇总条与「待我决定」队列，支持标题/工单号即时筛选 | 普通工单和团队工单的等待原因、下一步，点开直接同页展开原单 |
| 看方案、初稿和返修 | 同页展开原单「进度」与左侧「团队工单簿」；待定方向时直接边看稿边选 | 双方方案、顾问发现的问题、给执行者的清单、前后版本与复验 |
| 看系统为什么重新派工 | 原单「决定与记录」展开「角色、工具与派工记录」 | 目标协调读过哪些本单证据、要修哪一步、保留什么、接下来复验什么 |
| 签收、下载与同单续办 | 原单「成果与验收」 | 机器检查、本人核对条款、正文预览、SHA-256 归档与下一轮修改入口 |

## 上一版正式验收

2026-11-25，正式本机工作台 **8765** 已上线统一待办、角色协作证据和交付预览。Chrome 从首页进入已有的合成索引原单，核对了 **8/8** 机器验收和两个归档文件。真实多角色简报、两版退回签收及 Worker 重启后的协作恢复有各自的隔离验收记录。[本次发布](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/15#issuecomment-7160223953) · [已部署基线 903fb0c](https://github.com/dinggegu-dot/autoloop-outer-intelligence/tree/903fb0c19badc8479127be882b4ff8603b53afd4) · [隔离简报记录](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/903fb0c19badc8479127be882b4ff8603b53afd4/evidence/goal-team/authorized-workbench-live.json)

上一版的过程和证据归档在逐环节实现说明中。飞书工单接续、DSH 隔离实验和 AFR 研究交接都有各自的连接和验收范围。[运行方式与边界](docs/architecture/workbench-two-layer.md#d3-运行方式和其他入口) · [AFR 研究交接记录](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/903fb0c19badc8479127be882b4ff8603b53afd4/docs/testing/afr-integration.md) · [配套知识库 AFR](https://github.com/dinggegu-dot/atom-flow-research)

## 本机浏览源码

可运行的 V2 代码在 `codex/v2-outer-intelligence`。具备仓库访问权和本机 Python 3 时，可用独立临时目录打开网页预览。

~~~sh
git clone --branch codex/v2-outer-intelligence https://github.com/dinggegu-dot/autoloop-outer-intelligence.git
cd autoloop-outer-intelligence
preview=$(mktemp -d)
python3 -B 网页工作台/server.py --port 8875 --runtime "$preview/workbench" --hub-home "$preview/hub"
~~~

打开 <http://127.0.0.1:8875/> 浏览候选界面。正式团队入口、模型执行、Worker 和飞书桥按各自手册配置。[试点启动](docs/operations/pilot.md) · [正式升级与回退](docs/operations/formal-outer-canary.md) · [回归入口](scripts/check.py) · [长期架构与验收边界](docs/architecture/architecture-alignment.md)
