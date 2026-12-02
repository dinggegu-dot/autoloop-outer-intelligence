# Autoloop × AGY SDK 四核 SuperAgent 架构说明

原单进入澄清时，桌面可生成本机批量决策板和工作包依赖图（DAG）预览。选定答案后，界面把结果填入当前澄清。用户应核对草稿并明确同意本次澄清送模，再提交澄清和另行批准执行。飞书发送提醒，回到桌面原单完成这些操作。[原单交互](../../网页工作台/frontend/ticket_sections.js) · [工作台入口](../../网页工作台/server.py)

## 现役流程

决策板绑定工单版本和当前澄清，选项来自本机规则与固定对比示例。每轮最多 4 题、最多 2 轮。澄清许可和执行批准使用现役工单的授权流程，正式盲评照原单规则匿名展示与锁票。[确认漏斗](../../网页工作台/superagent/agy_sdk/confirmation_funnel.py) · [现役工作台实现](../../网页工作台/outer_workbench.py)

## CLI 与 SDK 适配器验证范围

四个角色提供独立的本机 `agy` CLI 适配入口，Python SDK 与本机编排各有自己的入口。现役派工、验收与盲评沿用工作台既有流程。[CLI 适配器](../../网页工作台/superagent/agy_sdk/cli_backend.py) · [编排实现](../../网页工作台/superagent/agy_sdk/agents.py)

| 角色 | 可验证行为 | 宿主边界 |
| --- | --- | --- |
| Super-Router | 生成结构化规划建议，提供并行断面对比适配入口 | 工作台原单负责澄清许可与执行批准 |
| Capability Worker | 接收工作包，校验依赖、并发调度与申报写域 | 宿主授权的执行器负责实际写入，按独立证据验收 |
| Shadow Verifier | 生成结构化只读核验分析 | 宿主独立核对验收证据并决定能否签发 |
| Steward | 从复盘材料生成候选规则和路由建议 | 候选经本人复核确认后方可生效 |

CLI 适配器要求显式传入 `allow_model_input=True`，当前入口在启动真实 CLI 前停止。用于合成验证的宿主 Seatbelt 配置使用临时主目录，拒绝访问私人主目录、钥匙串和外网。检测到程序只代表安装存在。Google CLI 可尝试使用系统钥匙串中的凭据，终端沙箱开关随平台支持情况而异。真实隔离账号、模型可用性与出站调用仍待验收。宿主必须独立验证才能签发成果。[Google CLI 认证](https://antigravity.google/docs/cli/install/) · [Google 终端沙箱](https://antigravity.google/docs/sandbox?tab=cli)

## 本机验证

从工作台目录用系统 Python 运行合成测试。该检查使用替身可执行文件，覆盖 CLI 权限、结构化协议和编排。Python SDK 配置和钩子可以在已有 SDK 依赖的独立环境另行检查。

~~~sh
cd 网页工作台
python3 -m unittest superagent.test_agy_superagent superagent.test_agy_cli_backend superagent.test_agy_orchestration_boundaries
~~~

依赖版本见 [SDK 依赖](../../requirements-agy.txt)。正式工作台的启动、授权与回退见 [试点启动](../operations/pilot.md) 和 [正式升级与回退](../operations/formal-outer-canary.md)。
