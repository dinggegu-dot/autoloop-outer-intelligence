// 兼容门面模块：原有 import('./goal_team.js') 与测试入口保持不变，实际实现已按职责拆分到 ./frontend/*。

export {
  preferenceDirectionConflict,
  projectGoalRow,
  projectTeamHandoffs,
  sortQueue,
} from './frontend/ticket_projection.js';

export {
  mountTeamProfileControl,
  mountTeamReviewControl,
  summarizeTeamChoices,
  teamRecipient,
  teamUsesAntigravity,
  teamUsesCodex,
} from './frontend/team_defaults.js';

export { mountGoalTeam } from './frontend/ticket_detail.js';
