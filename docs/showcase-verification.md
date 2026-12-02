# GitHub 首页展示核对

五张流程图按 [PR #57](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/57) 合并后的 V2 行为核对，源码基线为 `1d218e50a8fde5a97de0d02dee81ec089f3370b3`。团队澄清卡在飞书提示回到工作台确认。SSE 通知工作台刷新，断线时轮询接续。开发工单的 PR 卡片提供打开 PR 和复制 Codex 审计指令的入口。

两张界面截图沿用 [PR #55](https://github.com/dinggegu-dot/autoloop-outer-intelligence/pull/55) 审核过的隔离环境实拍，展示合成工单与小队设置。历史流程图保存在 [PR #16 合并提交](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/33d15613ffd4b4fe029a72302494658be057d1c9/docs/assets/workbench-two-layer.svg?raw=true)，从[历史说明页](architecture/workbench-two-layer.md)引用。

[首页](../README.md)直接内嵌 `docs/assets/` 下全部七张图。以下 SHA-256 对应图文件本身，两个展示分支的资产逐字节一致。

| 图文件 | 首页展示位置 | SHA-256 |
| --- | --- | --- |
| `autoloop-workflow.svg` | [从目标到交付](../README.md#从目标到交付) | `c593990166fcc179d53304c5e6c55b3afae758d15e0741c7472e26fb10564eef` |
| `autoloop-two-layers.svg` | [两层怎么分工](../README.md#两层怎么分工) | `b218562dfede4e18930212c84dc0662ee4a54c12d4f120653defe3fc9f8a7fde` |
| `autoloop-router.svg` | [Router 层怎么安排工单](../README.md#router-层怎么安排工单) | `c4426daf46a39cb15cf4eb8d6a89e920a0d9823333a09557573f4fbda7312bc2` |
| `autoloop-execution.svg` | [执行层怎么把工单做完](../README.md#执行层怎么把工单做完) | `91e74e2ba6e56da304e623b357fb8c738282e3fd4114896b59d285576af4069b` |
| `router-ticket-teams.svg` | [两层协同全景](../README.md#两层协同全景) | `60d75441eabfbedc73bfef4386560f93f0a53ab0aad75aa3a694ba4f8be3e1f5` |
| `autoloop-agent-team.png` | [Agent 小队](../README.md#agent-小队) | `8d2184168e16005c5b119caeac62bbc4802a69f15568e4c92d197ad74bac6bdb` |
| `autoloop-workbench.png` | [使用效果](../README.md#使用效果) | `b8da6355d4809c2d9f0feee89eb2ae144c552bcc00e34d8f5786ae846f86e762` |

流程图以[工单分工与验收说明](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/docs/product/router-ticket-teams.md)为起点，并核对了[等待时释放执行名额](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/waiting-slot-real-api.json)、[角色选择回执](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/select-ticket-team.json)及[简单与复杂路线实测](https://github.com/dinggegu-dot/autoloop-outer-intelligence/blob/1d218e50a8fde5a97de0d02dee81ec089f3370b3/evidence/goal-team/router-ticket-teams.json)。

五张 SVG 通过 XML 校验，并在 Chrome 中按原始尺寸及 README 展示尺寸复核了文字和箭头。两张 PNG 的 SHA-256 与仓库二进制白名单一致，目视核对和文件元数据检查均通过。
