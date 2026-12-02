# GitHub 首页展示核对

2026 年 12 月 2 日同步最新 V2 能力（统一 ES Module 前端、SSE 实时进度流、多版本 Diff 与原文退回批注、快捷模板与本机只读参考、双端结构化澄清卡、开发单推送后 Codex 集中审计、单步局部小错快修、Antigravity 隔离沙箱受控自测与 30 天小队复盘看板），对应已合并源码提交 `1d218e5`（[PR #57](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57)）。

本次同时清理了 `docs/assets/` 中已过时的旧版 `workbench-two-layer.svg`（历史说明页 `docs/architecture/workbench-two-layer.md` 改为指向 `903fb0c` 归档提交），确保 `docs/assets/` 内全部 **7 张**最新图片均以 `![...](docs/assets/...)` 直接平铺展示在 `README.md` 表面，不再存在仅通过文字链接才能点开的图或留在文件夹中未展示的图。

| 图 | 首页展示位置 | 核对依据 |
| --- | --- | --- |
| Autoloop 的工单怎么跑（`autoloop-workflow.svg`） | `## 从目标到交付`（直接内嵌） | [工单流程与同单续办](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/product/router-ticket-teams.md) · [PR #57](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57) |
| Router 和工单小队怎么分工（`autoloop-two-layers.svg`） | `## 两层怎么分工`（直接内嵌） | [当前版本分工与验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/product/router-ticket-teams.md) · [PR #57](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57) |
| Router 层怎么安排工单（`autoloop-router.svg`） | `## Router 层怎么安排工单`（直接内嵌） | [工单等待期间释放执行名额](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/waiting-slot-real-api.json) · [角色选择及实际 Codex 回执](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/select-ticket-team.json) |
| 执行层怎么把工单做完（`autoloop-execution.svg`） | `## 执行层怎么把工单做完`（直接内嵌） | [简单与复杂路线的实测、审稿续办与下载](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/router-ticket-teams.json) · [PR #57](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57) |
| Autoloop 两层协同全景（`router-ticket-teams.svg`） | `## 两层协同全景`（直接内嵌） | [当前版本分工与验收](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/product/router-ticket-teams.md) · [PR #57](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57) |
| Agent 小队设置（`autoloop-agent-team.png`） | `## Agent 小队`（直接内嵌） | Chrome 隔离预览实拍，服务端持久化保存后呈现「本机已同步 · 跨浏览器通用」状态与五个角色职责说明，执行者选用 Google Antigravity（Gemini 4 Hydrogen）。不含任何个人资料或第三方装饰图。SHA-256：`8d2184168e16005c5b119caeac62bbc4802a69f15568e4c92d197ad74bac6bdb`。 |
| 从工作台到原单成果（`autoloop-workbench.png`） | `## 使用效果`（直接内嵌） | Chrome 隔离预览实拍，使用 100% 合成工单（社区读书会十月活动简报、周末植物园亲子导览手册、季度产品发布会流程核对单、自动化回归测试报告汇总工具），省略第三方装饰图，展示统一单壳层首页队列与同页展开的团队工单簿及交付验收详情。SHA-256：`b8da6355d4809c2d9f0feee89eb2ae144c552bcc00e34d8f5786ae846f86e762`。 |

全部 5 张 SVG 架构/流程图均已通过 XML 结构校验与无头 Chrome 1:1 全幅渲染目视复核，确认无文字溢出、重叠或箭头错位；两张 PNG 界面图均来自隔离合成实例并匹配仓库白名单 SHA-256，不含任何隐私或凭据。
