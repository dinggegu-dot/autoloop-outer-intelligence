# GitHub 首页展示核对

本次升级按 **AGY SDK 四核 SuperAgent** 新架构（`网页工作台/superagent/agy_sdk/`、`网页工作台/frontend/decision_board.js` 与双端一键决策板）全面刷新了全部 6 张 SVG 架构/流程图，并移除了已被 `autoloop-superagent-four-agents.svg` 替代的旧版 `autoloop-two-layers.svg`。

两张界面截图沿用 [PR #55](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/55) 审核过的隔离环境实拍，展示统一单壳合成工单与跨浏览器小队设置。历史三段流程图保存在 [PR #16 合并提交](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/33d15613ffd4b4fe029a72302494658be057d1c9/docs/assets/workbench-two-layer.svg?raw=true)，从[历史说明页](architecture/workbench-two-layer.md)引用。

[首页](../README.md)直接以 `![...](docs/assets/...)` 表面内嵌 `docs/assets/` 下的全部 **8 张图**，零文字链接藏图、零目录闲置图。以下 SHA-256 对应图文件本身，开发分支与首页展示分支的资产逐字节一致。

| 图文件 | 首页展示位置 | SHA-256 |
| --- | --- | --- |
| `autoloop-workflow.svg` | [从目标到交付](../README.md#从目标到交付) | `b1dd915fdd1956fae3a0044b26282163210e4d709e8d47b27a06e97292cbb953` |
| `autoloop-superagent-four-agents.svg` | [AGY SDK 四核 SuperAgent 功能设计](../README.md#agy-sdk-四核-superagent-功能设计) | `4ae1c6fae32a7f0bb1c1c2dc40e19407e738fff28a153d5a7ddc54ea3ae7e54b` |
| `autoloop-confirmation-contrast.svg` | [复杂确认漏斗与并发决策断面对比](../README.md#复杂确认漏斗与并发决策断面对比) | `6d4891a1ac6d124913b55715963c9fb8538602eaf463c7f8f776ece9dec701c3` |
| `autoloop-router.svg` | [Router 层怎么调度与拆包](../README.md#router-层怎么调度与拆包) | `9eae0f3ff4d2cfa55be0df723b7892115bfc8ec48b14928b2c0f545014498d23` |
| `autoloop-execution.svg` | [执行层怎么做得又快又稳](../README.md#执行层怎么做得又快又稳) | `7c764be91fa226c6f3a3725cfca9014b9254d18c23d131b270b7d3c4170564b6` |
| `router-ticket-teams.svg` | [全景架构与审计闭环](../README.md#全景架构与审计闭环) | `125ed8e88dc5172be1177fecdbe7c678d12c224f8fb07f7ab25f8a54cf56d423` |
| `autoloop-agent-team.png` | [Agent 小队](../README.md#agent-小队) | `8d2184168e16005c5b119caeac62bbc4802a69f15568e4c92d197ad74bac6bdb` |
| `autoloop-workbench.png` | [使用效果](../README.md#使用效果) | `b8da6355d4809c2d9f0feee89eb2ae144c552bcc00e34d8f5786ae846f86e762` |

全部 6 张 SVG 均已通过 XML 结构校验与无头 Chrome 1:1 全幅渲染逐张目视复核，确认无文字溢出、重叠或箭头错位；两张 PNG 的 SHA-256 与仓库二进制白名单一致，不含任何隐私或凭据。
