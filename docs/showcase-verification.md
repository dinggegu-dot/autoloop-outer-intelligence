# GitHub 首页展示核对

六张 SVG 按桌面原单和 AGY 适配器的实际边界绘制。决策板在本机预览，选定内容填入本单澄清，核对并许可本次送模后提交，执行另行批准。飞书负责提醒。四核、DAG 和影子核验图表示可独立验证的适配器，现役工单沿用工作台派工与验收。工作包申报写域，实际写入由宿主授权的执行器负责。本机合成测试覆盖 CLI 协议与编排。当前入口会在真实 CLI 启动前停止，真实账号、模型和在线调用仍待验证。

源码链接固定到同一 V2 版本。[桌面澄清与模型输入许可](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/frontend/ticket_sections.js) · [决策板和批准的服务端入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/server.py) · [现役工单与批准流程](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/outer_workbench.py) · [飞书提醒与原单入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/outer_channels.py) · [本机确认漏斗](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/superagent/agy_sdk/confirmation_funnel.py) · [AGY 配置和编排适配器](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/superagent/agy_sdk/agents.py) · [Antigravity CLI 适配器](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/superagent/agy_sdk/cli_backend.py) · [CLI 合成测试](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/superagent/test_agy_cli_backend.py) · [SDK 与合成测试](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/b5a6304668192f0a58d06b63c3a4df7b1b20f5d2/网页工作台/superagent/test_agy_superagent.py)

两张 PNG 为隔离环境下基于 [PR #66](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/66) 合成公开工单实拍的新版「多 Agent 运行中枢」与「精简工作台 / 前置确认决策板」截图（省略第三方装饰图，不含真实工单与个人数据）。早期三段流程图见[历史说明页](architecture/workbench-two-layer.md)。

[首页](../README.md)直接内嵌全部八张图。摘要计算自图文件，V2 和首页展示分支使用逐字节相同的图。

| 图文件 | 首页展示位置 | SHA-256 |
| --- | --- | --- |
| `autoloop-workflow.svg` | [从目标到交付](../README.md#从目标到交付) | `a7413b12694e45a51efa1bb6fae2aae91b7311d8b573991a28970e6d8ef2b473` |
| `autoloop-superagent-four-agents.svg` | [AGY SDK 四核 SuperAgent 功能设计](../README.md#agy-sdk-四核-superagent-功能设计) | `b9892178f65d81ac2eccc33538091bd0994d1a6882e827ce653acab60470d783` |
| `autoloop-confirmation-contrast.svg` | [复杂确认与决策断面对比](../README.md#复杂确认与决策断面对比) | `c4d0ef84ba6c46fb96a586a1b6bae309650d5b066aa15e849ea21ec7416c95ba` |
| `autoloop-router.svg` | [Router 层怎么规划与拆包](../README.md#router-层怎么规划与拆包) | `7ecf7905be20823951cd3c79917804bfb50e6e72e6b5a27d4c26f27b3e419caf` |
| `autoloop-execution.svg` | [执行适配器怎么验证](../README.md#执行适配器怎么验证) | `362d569b3c3fb7f1382cca868d4b09d09733d2e28eebf5f87a2cd7e87d9317d2` |
| `router-ticket-teams.svg` | [全景架构与审计闭环](../README.md#全景架构与审计闭环) | `eb9a2019da1a903e0d48c3dff24a33697f4efca76d3bafb060b08336785f90fc` |
| `autoloop-agent-team.png` | [Agent 中枢](../README.md#agent-中枢) | `62fe5f6a08269cdb35affdaacad775b06181f12a88bc6d98558ae97954ae2add` |
| `autoloop-workbench.png` | [使用效果](../README.md#使用效果) | `a20257a426d56fa8af351cd62e12d71e289696d24e167a4174f6be9dd73dd4ff` |

六张 SVG 均通过 XML 校验。两张 PNG 已按 1280 像素原宽及 620 像素展示宽度目视核对。两种尺寸下均可辨认主要状态与决策选项，未见文字截断或重叠。620 像素下导航和统计表小字偏小，首页图下提供原图入口。两张 PNG 的 SHA-256 与 V2 的 `scripts/check_repository.py` 白名单一致。
