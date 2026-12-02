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

CLI 适配器默认处于离线安全锁状态（`live_boundary_approved=False`），且每次调用均强制校验 `allow_model_input is True`。仅当满足以下全部条件时才启用免 API Key 的实时运行：

- **官方代码签名校验**：仅接受无符号链接、无组/他写权限、无异常 ACL（主目录仅允许 macOS 默认 deny 条目）且通过 macOS `/usr/bin/codesign --verify --strict`（Google LLC `TeamIdentifier=EQHXZ8M8AV` 且 `Identifier` 为官方 `agy`/`cli`）校验的 `agy` 可执行文件；
- **默认拒绝（`(deny default)`）实时 Seatbelt 沙箱**：使用独立 `/private/tmp/autoloop-agy-*` 0700 临时主目录，仅只读挂载钥匙串目录与 `com.apple.security.plist`（严禁写钥匙串，严禁访问 `~/Documents`、`~/.ssh`、`~/.codex`、`~/.gemini`、工作区与外部临时文件），仅允许 HTTPS 443 出站、DNS 与内部随机本地回环端口，明确封禁 `8765` 与当前试点工作台端口，且 `process-exec` 仅允许已验签 `agy` 与 `/usr/bin/security`；
- **隔离试点入口**：正式 8765 实例永久关闭试单接口（返回 404）；仅在非 8765 端口且 `/private/tmp` 隔离目录以 `--agy-live-pilot` 启动时，开放受会话、CSRF 与双钥匙布尔确认保护的 `POST /api/outer/agy-pilot-run`。宿主仍须独立验证写域与交付证据才允许签发。[Google CLI 认证](https://antigravity.google/docs/cli/install/) · [Google 终端沙箱](https://antigravity.google/docs/sandbox?tab=cli)

## 本机验证

从工作台目录用系统 Python 运行合成测试。该检查使用替身可执行文件，覆盖 CLI 权限、结构化协议和编排。Python SDK 配置和钩子可以在已有 SDK 依赖的独立环境另行检查。

~~~sh
cd 网页工作台
python3 -m unittest superagent.test_agy_superagent superagent.test_agy_cli_backend superagent.test_agy_orchestration_boundaries
~~~

依赖版本见 [SDK 依赖](../../requirements-agy.txt)。正式工作台的启动、授权与回退见 [试点启动](../operations/pilot.md) 和 [正式升级与回退](../operations/formal-outer-canary.md)。
