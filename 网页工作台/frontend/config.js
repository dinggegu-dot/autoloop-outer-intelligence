// 统一前端入口能力配置。独立工作台与正式灰度工作台共用同一套 ES Module，仅通过显式配置区分能力与接口前缀。

export const STANDALONE_CONFIG = Object.freeze({
  mode: 'standalone',
  allowPlainCreation: true,
  formalModelInputConsent: false,
  apiPrefix: '/api/outer',
  draftsEndpoint: '/api/outer',
  streamEndpoint: '/api/outer/stream',
  teamStatsEndpoint: '/api/outer/team-stats',
  templatesEndpoint: '/api/outer/templates',
  agyStatusEndpoint: '/api/outer/agy-status',
  runtimeStatusEndpoint: '/api/outer/runtime-status',
  stewardInsightsEndpoint: '/api/outer/steward-insights',
  applyStewardInsightEndpoint: '/api/outer/apply_steward_insight',
  tasksEndpoint: '/api/tasks',
  taskApiPrefix: '/api/tasks',
  assetBase: '/',
  homeUrl: '/',
  ledgerUrl: '#tickets',
  outerCapabilities: Object.freeze({
    allowEdits: true,
    allowArtifactSignoff: true,
    allowOptionalSignoff: true,
    allowComposerLaunch: true,
    emptyLedgerText: '发布一个目标，开始第一段航程。',
    mapLinkFollowsChosen: true,
    approveOnlyContractBinding: false,
  }),
});

export const FORMAL_CANARY_CONFIG = Object.freeze({
  mode: 'formal-canary',
  allowPlainCreation: false,
  formalModelInputConsent: true,
  apiPrefix: '/api/outer-canary',
  draftsEndpoint: '/api/outer-canary/drafts',
  streamEndpoint: '/api/outer-canary/stream',
  teamStatsEndpoint: '/api/outer-canary/team-stats',
  templatesEndpoint: '/api/outer-canary/templates',
  agyStatusEndpoint: '/api/outer-canary/agy-status',
  runtimeStatusEndpoint: '/api/outer-canary/runtime-status',
  stewardInsightsEndpoint: '/api/outer-canary/steward-insights',
  applyStewardInsightEndpoint: '/api/outer-canary/apply_steward_insight',
  tasksEndpoint: '/api/tasks',
  taskApiPrefix: '/api/outer-canary/tasks',
  assetBase: '/outer-canary/',
  homeUrl: '/#tasks',
  ledgerUrl: '/workbench',
  outerCapabilities: Object.freeze({
    allowEdits: false,
    allowArtifactSignoff: false,
    allowOptionalSignoff: false,
    allowComposerLaunch: false,
    emptyLedgerText: '请从工单工作台新建工单。',
    mapLinkFollowsChosen: false,
    approveOnlyContractBinding: true,
  }),
});

export function createEntryConfig(overrides = {}) {
  const base = overrides.mode === 'formal-canary' ? FORMAL_CANARY_CONFIG : STANDALONE_CONFIG;
  return {
    ...base,
    ...overrides,
    outerCapabilities: {
      ...base.outerCapabilities,
      ...(overrides.outerCapabilities || {}),
    },
  };
}

export function outerCommandUrl(config, command) {
  const prefix = (config?.apiPrefix || '/api/outer').replace(/\/+$/, '');
  return `${prefix}/${command}`;
}

export function taskArtifactUrl(config, ticketId, params) {
  const prefix = (config?.taskApiPrefix || '/api/tasks').replace(/\/+$/, '');
  const query = params instanceof URLSearchParams ? params.toString() : new URLSearchParams(params).toString();
  return `${prefix}/${encodeURIComponent(ticketId)}/artifact?${query}`;
}

export function taskDraftPreviewUrl(config, ticketId, params) {
  const prefix = (config?.taskApiPrefix || '/api/tasks').replace(/\/+$/, '');
  const query = params instanceof URLSearchParams ? params.toString() : new URLSearchParams(params).toString();
  return `${prefix}/${encodeURIComponent(ticketId)}/draft-preview?${query}`;
}
