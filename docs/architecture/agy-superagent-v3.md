# Autoloop × AGY SDK 四核 SuperAgent 架构说明

原单进入澄清时，桌面可生成本机批量决策板和工作包依赖图（DAG）预览。选定答案后，界面把结果填入当前澄清。用户应核对草稿并明确同意本次澄清送模，再提交澄清和另行批准执行。飞书发送提醒，回到桌面原单完成这些操作。[原单交互](../../网页工作台/frontend/ticket_sections.js) · [工作台入口](../../网页工作台/server.py)

## 现役流程

决策板绑定工单版本和当前澄清，选项来自本机规则与固定对比示例。每轮最多 4 题、最多 2 轮。澄清许可和执行批准使用现役工单的授权流程，正式盲评照原单规则匿名展示与锁票。[确认漏斗](../../网页工作台/superagent/agy_sdk/confirmation_funnel.py) · [现役工作台实现](../../网页工作台/outer_workbench.py)

## SDK 适配器与验证范围

| 角色 | 可验证行为 | 边界 |
| --- | --- | --- |
| Super-Router | 本机规划生成结构化决策板、声明的工作包和依赖图 | SDK 默认限于只读规划，在线断面对比单独调用并要求本次模型输入授权 |
| Capability Worker | 工作包申报写域，调度测试检查并行写域冲突和文件回执 | SDK 配置默认只读，在隔离环境验证。实际写入由宿主授权的执行器负责 |
| Shadow Verifier | 启动预热回调、接收结果并记录结构化核验结果 | SDK 工具为只读核验，合成回调覆盖合流行为 |
| Steward | 从合成的退回记录、审计意见和统计生成候选分析 | 候选仅供复核，配置和规则由本人确认 |

适配器测试覆盖依赖排序、独立工作并行、单分支暂停与计时，以及 SDK 配置和 hooks 接口。现役派工、验收与盲评继续使用工作台既有流程。合成测试的计时仅说明该测试输入和环境下的调度表现。[编排实现](../../网页工作台/superagent/agy_sdk/agents.py) · [策略实现](../../网页工作台/superagent/agy_sdk/policies.py) · [生命周期桥](../../网页工作台/superagent/agy_sdk/hooks_bridge.py)

## 本机验证

已有对应依赖的隔离环境可从工作台目录运行以下检查。测试分别覆盖本机逻辑和已安装 SDK 的配置与钩子，使用合成输入。

~~~sh
cd 网页工作台
python -m unittest superagent.test_agy_superagent superagent.test_agy_orchestration_boundaries
~~~

依赖版本见 [SDK 依赖](../../requirements-agy.txt)。正式工作台的启动、授权与回退见 [试点启动](../operations/pilot.md) 和 [正式升级与回退](../operations/formal-outer-canary.md)。
