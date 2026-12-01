# GitHub 首页展示核对

2026 年 12 月 1 日同步统一单壳层工作台界面、跨浏览器服务端默认小队与全部 5 张架构/流程图，对应源码提交为 `c655a9e`（[PR #54](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/54)）。

| 图 | 核对依据 |
| --- | --- |
| Autoloop 的工单怎么跑（`autoloop-workflow.svg`） | [工单流程与同单续办](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/c655a9e9249466df3b7e175a4152c4bef1431648/docs/product/router-ticket-teams.md) |
| Router 层怎么安排工单（`autoloop-router.svg`） | [工单等待期间释放执行名额](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/evidence/goal-team/waiting-slot-real-api.json) · [角色选择及实际 Codex 回执](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/evidence/goal-team/select-ticket-team.json) |
| 执行层怎么把工单做完（`autoloop-execution.svg`） | [简单与复杂路线的实测、审稿续办与下载](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/be19e116fb4f6abe6e1ad8aeef550c2e75326fe8/evidence/goal-team/router-ticket-teams.json) · [当前分工与本轮验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/c655a9e9249466df3b7e175a4152c4bef1431648/docs/product/router-ticket-teams.md) |
| Router 与工单小队两层分工（`router-ticket-teams.svg` / `autoloop-two-layers.svg`） | [当前版本分工与验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/c655a9e9249466df3b7e175a4152c4bef1431648/docs/product/router-ticket-teams.md) |
| Agent 小队设置（`autoloop-agent-team.png`） | Chrome 隔离预览实拍，服务端持久化保存后呈现「本机已同步 · 跨浏览器通用」状态与五个角色职责说明，执行者选用 Google Antigravity（Gemini 4 Hydrogen）。不含任何个人资料或第三方装饰图。SHA-256：`8d2184168e16005c5b119caeac62bbc4802a69f15568e4c92d197ad74bac6bdb`。 |
| 从工作台到原单成果（`autoloop-workbench.png`） | Chrome 隔离预览实拍，使用 100% 合成工单（社区读书会十月活动简报、周末植物园亲子导览手册、季度产品发布会流程核对单、自动化回归测试报告汇总工具），省略第三方装饰图，展示统一单壳层首页队列与同页展开的团队工单簿及交付验收详情。SHA-256：`b8da6355d4809c2d9f0feee89eb2ae144c552bcc00e34d8f5786ae846f86e762`。 |

全部 5 张 SVG 架构/流程图均核验 XML 结构完整并经无头渲染目视复核，确认无文字溢出、重叠或箭头错位；两张 PNG 界面图均来自隔离合成实例，不含任何隐私或凭据。
