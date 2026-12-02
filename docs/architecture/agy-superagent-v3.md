# Autoloop × AGY SDK 四核 SuperAgent 架构说明

原单进入澄清时，桌面可生成本机批量决策板和工作包依赖图（DAG）预览。选定答案后，界面把结果填入当前澄清。用户应核对草稿并明确同意本次澄清送模，再提交澄清和另行批准执行。飞书发送提醒，回到桌面原单完成这些操作。[原单交互](../../网页工作台/frontend/ticket_sections.js) · [工作台入口](../../网页工作台/server.py)

## 现役流程

决策板绑定工单版本和当前澄清，选项来自本机规则与固定对比示例。每轮最多 4 题、最多 2 轮。澄清许可和执行批准使用现役工单的授权流程，正式盲评照原单规则匿名展示与锁票。[确认漏斗](../../网页工作台/superagent/agy_sdk/confirmation_funnel.py) · [现役工作台实现](../../网页工作台/outer_workbench.py)

## SDK 与免 API Key CLI 适配器验证范围

全部四个核心 Agent 均支持通过 **Google Antigravity** 执行，按 **`agy` CLI（免 API Key，默认首选）> `google-antigravity` Python SDK > 本机确定性回退** 选择适配器。所有在线调用均强制要求显式传入 `allow_model_input=True`，默认保持关闭；CLI 子进程在 macOS 下强制套用 Seatbelt 沙箱与 `toolPermission=strict` 协议校验。[免 Key CLI 适配器](../../网页工作台/superagent/agy_sdk/cli_backend.py)

| 角色 | 可验证行为 | 免 Key `agy` CLI 默认角色档位与边界 |
| --- | --- | --- |
| Super-Router | 本机规划生成结构化决策板、工作包和依赖图，支持 `run_super_router_triage` 与并发断面对比 | 路由 `gemini-4-neon-medium`，对比 `Builder(neon-low) ‖ Challenger(neon-medium)`；在线对比要求本次模型输入授权 |
| Capability Worker | 工作包申报写域，支持 `execute_with_agy_cli` 真并行子进程与写域冲突检查 | `gemini-4-carbon-medium`（可按包覆盖）；实际文件写入与验收由宿主授权执行器负责 |
| Shadow Verifier | 启动预热回调、并行合流复核并输出结构化取证报告 | `gemini-4-neon-low`；严格只读，缺失独立验收证据时阻断签发 |
| Steward | 从退回记录、审计意见和统计提炼候选规则与路由建议，支持 `distill_insights_with_agy_cli` | `gemini-4-neon-low`；候选仅供复核，配置和规则经本人确认才生效 |

适配器测试覆盖依赖排序、独立工作并行、单分支暂停与计时、免 Key `agy` CLI 并发协议防篡改，以及 SDK 配置和 hooks 接口。现役派工、验收与盲评继续使用工作台既有流程。[编排实现](../../网页工作台/superagent/agy_sdk/agents.py) · [策略实现](../../网页工作台/superagent/agy_sdk/policies.py) · [生命周期桥](../../网页工作台/superagent/agy_sdk/hooks_bridge.py) · [免 Key CLI 适配器](../../网页工作台/superagent/agy_sdk/cli_backend.py)

## 本机验证

系统 Python 3.9 可直接运行本机编排与免 API Key `agy` CLI 适配器测试（无需任何 API Key，直接复用本机 Antigravity Google 账号登录态）；如需额外验证 `google-antigravity` Python SDK，可在独立 Python 3.11/3.12 环境安装依赖：

~~~sh
cd 网页工作台
python3 -m unittest superagent.test_agy_superagent superagent.test_agy_cli_backend superagent.test_agy_orchestration_boundaries
~~~

依赖版本见 [SDK 依赖](../../requirements-agy.txt)。正式工作台的启动、授权与回退见 [试点启动](../operations/pilot.md) 和 [正式升级与回退](../operations/formal-outer-canary.md)。
