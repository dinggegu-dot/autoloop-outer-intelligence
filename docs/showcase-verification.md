# GitHub 首页展示核对

六张 SVG 按现役桌面原单与双 CLI（Codex CLI + Antigravity CLI）平权架构的实际边界绘制。决策板在本机预览，选定内容填入本单澄清，按实际所选软件厂商核对并许可本次送模后提交，执行另行批准。飞书负责提醒。`CodexDriver` 与 `AgyDriver` 共享 `structured-only` / `workspace-ro` / `workspace-rw` 三种模式；大仓库通过隔离 `git worktree` 拆分独占写域，AGY 启用 S2 单层 Seatbelt 与 Apple Developer ID `EQHXZ8M8AV` 代码签名核验。离线全量回归与隔离实机探针均已验证。

源码链接固定到同一 V2 版本。[桌面澄清与模型输入许可](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/frontend/ticket_sections.js) · [决策板和批准的服务端入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/server.py) · [现役工单与批准流程](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/outer_workbench.py) · [飞书提醒与原单入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/outer_channels.py) · [本机确认漏斗](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/agy_sdk/confirmation_funnel.py) · [统一编排与四核入口](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/agy_sdk/agents.py) · [Antigravity CLI 适配器](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/agy_sdk/cli_backend.py) · [AGY 驱动与 S2 Seatbelt](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/drivers/agy_driver.py) · [Codex 驱动](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/drivers/codex_driver.py) · [大仓库 Worktree 管理](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/worktree_manager.py) · [Profile v7 角色预设](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/team_profiles.py) · [双 CLI 驱动测试](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/test_dual_cli_drivers.py) · [CLI 合成测试](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/test_agy_cli_backend.py) · [SDK 与合成测试](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/dc2b23fc430b303c8e46f7050e190cb56a691a21/网页工作台/superagent/test_agy_superagent.py)

两张 PNG 为隔离环境下基于合成公开工单实拍的双 CLI 平权版「多 Agent 运行中枢」与「精简工作台 / 纯 AGY 动态厂商建单授权 / 前置确认决策板」截图（省略第三方装饰图，不含真实工单与个人数据）。早期三段流程图见[历史说明页](architecture/workbench-two-layer.md)。

[首页](../README.md)直接内嵌全部八张图。摘要计算自图文件，V2 和首页展示分支使用逐字节相同的图。

| 图文件 | 首页展示位置 | SHA-256 |
| --- | --- | --- |
| `autoloop-workflow.svg` | [从目标到交付](../README.md#从目标到交付) | `f2422411716dc57646756aa486bb21e59458089df9dd4acb8a256f53c9c1dd1f` |
| `autoloop-superagent-four-agents.svg` | [双 CLI 四核 SuperAgent 架构](../README.md#双-cli-四核-superagent-架构) | `e5cc41a1bda3da67b6590ab252dae946302e5762185c7a1cf903a5fca5694ad5` |
| `autoloop-confirmation-contrast.svg` | [复杂确认与决策断面对比](../README.md#复杂确认与决策断面对比) | `0a339d5fbcfa64f4f2f50b671f2e6750c028b3cec77fb349635882512d9d5029` |
| `autoloop-router.svg` | [Router 层怎么规划与拆包](../README.md#router-层怎么规划与拆包) | `060b75ed2fb01600bab7f591f3e1cf4b8bbe4949b43616520dcabda77c85d687` |
| `autoloop-execution.svg` | [双 CLI 平权执行与影子核验](../README.md#双-cli-平权执行与影子核验) | `02b63e326e9842a3537f66707e32869bfb2d0b50864b31cf45953fb7bd41d090` |
| `router-ticket-teams.svg` | [全景架构与审计闭环](../README.md#全景架构与审计闭环) | `7b3e08a901f3e923a84e503ef54a1278766d090db75ac97996982457b899a833` |
| `autoloop-agent-team.png` | [Agent 中枢](../README.md#agent-中枢) | `5d42091ffac9f21f8139b76b3233f262b1afdb0a7874bc641e218f17fa5bb7c7` |
| `autoloop-workbench.png` | [使用效果](../README.md#使用效果) | `b47a7a3c17e0450b8f716745625030f85859d2cd2b520708cd237cef81a4aec2` |

六张 SVG 均通过 XML 校验并经 Chrome 原尺寸实拍目视核对。两张 PNG 已按 1280 像素原宽及 620 像素展示宽度目视核对，主要状态、动态厂商许可与决策选项均可清晰辨认，未见文字截断、重叠或第三方装饰图；首页图下提供原图入口。两张 PNG 的 SHA-256 与 V2 的 `scripts/check_repository.py` 白名单一致。
