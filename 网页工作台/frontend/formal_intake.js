// 正式工作台建单、小队默认同步、未确认请求冻结、系统默认显式回退与合成试单控制器。
// 替代原先塞在 prepare_formal_canary.py 里的约 700 行内联 JavaScript 字符串。

import { ENTRY_CONFIG } from './entry_config.js';
import { mountLocalRefPicker } from './local_refs.js';
import {
  createTeamDefaultsSync,
  DEFAULT_TEAM_STORAGE_KEY,
  teamRecipient,
  teamUsesAntigravity,
  teamUsesCodex,
} from './team_defaults.js';
import { mountTeamStatsPanel } from './team_stats_panel.js';
import { createTemplateStore, mountTemplateBar } from './ticket_templates.js';

const REVIEW_MODE_SUMMARY = {
  '': '简单直接做，复杂再比较',
  review: '主动比较双方案，由团队判断',
  review_and_decide: '分步交付，第 2 步请我定方向',
};

export function mountFormalIntake({
  form,
  node = sel => document.querySelector(sel),
  canaryRequest,
  homeQueue = null,
  getWorking = () => false,
  setWorking = () => {},
  getRequestId = () => null,
  setRequestId = () => {},
  showModal = () => {},
  config = ENTRY_CONFIG,
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
  confirmFn = typeof confirm === 'function' ? confirm : null,
  importModule = url => import(url),
} = {}) {
  const assetBase = config.assetBase || '/outer-canary/';
  const teamMode = node('#outer-goal-team');
  const teamConsent = node('#outer-team-consent');
  const intakeStatus = node('#outer-intake-status');
  const newRequestBtn = node('#outer-new-request-btn');
  const teamModelFields = form?.querySelector('fieldset.model-fields');
  const teamSummaryBar = node('#outer-team-summary-bar');
  const teamSummaryTitle = node('#outer-team-summary-title');
  const teamSummaryDetail = node('#outer-team-summary-detail');
  const teamSummaryEdit = node('#outer-team-summary-edit');
  const teamFallbackBox = node('#outer-team-fallback-box');
  const useSystemDefaultInput = node('#outer-team-use-system-default');
  const retrySyncBtn = node('#outer-team-retry-sync');
  const hubSummary = node('#formal-default-team-summary');
  const hubConfig = node('#formal-team-config-details');
  const hubRetry = node('#formal-team-config-retry');

  let teamProfile = null;
  let defaultTeamControl = null;
  let summarizeTeamFn = null;
  let ensureTeamDefaultsReady = null;
  let formEditVersion = 0;
  let dialogOpenGen = 0;
  let submitGeneration = 0;
  let pendingTeamSubmit = null;
  let pendingTeamDraft = null;
  let localRefPicker = null;
  let clonedRoles;
  let templateBar = null;
  let teamStatsPanel = null;

  const sync = createTeamDefaultsSync({
    request: canaryRequest,
    config,
    storageKey: DEFAULT_TEAM_STORAGE_KEY,
    storage,
    confirmFn,
    summarizeFn: (choices, cat) => (summarizeTeamFn
      ? summarizeTeamFn(choices, cat)
      : { detail: choices ? '已更新自定义分工' : '系统默认小队' }),
    getTeamProfile: () => teamProfile,
    getDefaultTeamControl: () => defaultTeamControl,
    hasPendingSubmit: () => Boolean(pendingTeamSubmit),
    onFallbackCleared: wasFallback => {
      if (useSystemDefaultInput) useSystemDefaultInput.checked = false;
      if (wasFallback && teamConsent) teamConsent.checked = false;
    },
    onStateChange: () => {
      if (teamConsent) syncConsentRecipient();
      else syncTeamSummary();
    },
    initialState: node('#outer-team-profile-anchor') ? 'loading' : 'ready',
  });

  const syncPendingSubmitUI = () => {
    const working = getWorking();
    if (newRequestBtn) newRequestBtn.hidden = !pendingTeamSubmit || working;
    for (const id of ['#outer-canary-submit', '#outer-team-canary-submit']) {
      const btn = node(id);
      if (btn) btn.disabled = Boolean(pendingTeamSubmit || working);
    }
  };

  const effectiveTeamChoices = () => {
    if (clonedRoles !== undefined) return clonedRoles;
    if (sync.useSystemDefaultFallback && !teamProfile?.isDirty()) return null;
    return teamProfile ? teamProfile.choices() : sync.savedRoles;
  };

  const currentTeamDraft = () => {
    let choicesJson = '';
    try { choicesJson = JSON.stringify(effectiveTeamChoices()); } catch { choicesJson = 'invalid'; }
    return JSON.stringify({
      team: Boolean(teamMode?.checked),
      name: form.elements.name?.value.trim() || '',
      goal: form.elements.goal?.value.trim() || '',
      acceptance: form.elements.acceptance?.value.trim() || '',
      mode: node('#outer-team-review-mode')?.value || '',
      systemDefaultFallback: Boolean(sync.useSystemDefaultFallback && !teamProfile?.isDirty()),
      choicesJson,
      references: localRefPicker?.formatBlock() || '',
    });
  };

  const clearPendingSubmit = (clearStatus = false) => {
    pendingTeamSubmit = null;
    pendingTeamDraft = null;
    setRequestId(null);
    if (sync.state === 'ready' && sync.useSystemDefaultFallback) {
      sync.useSystemDefaultFallback = false;
      if (useSystemDefaultInput) useSystemDefaultInput.checked = false;
      if (teamConsent) teamConsent.checked = false;
    }
    syncPendingSubmitUI();
    syncConsentRecipient();
    if (clearStatus && intakeStatus) intakeStatus.textContent = '';
  };

  const clearPendingIfDraftChanged = () => {
    if (!pendingTeamSubmit) { setRequestId(null); return; }
    if (currentTeamDraft() !== pendingTeamDraft) clearPendingSubmit(false);
  };

  function syncHubConfig(dirty = Boolean(defaultTeamControl?.isDirty())) {
    if (!hubConfig) return;
    const failed = sync.state === 'error';
    if (failed || dirty) hubConfig.open = true;
    if (hubRetry) hubRetry.hidden = !failed;
    if (!hubSummary) return;
    const label = summarizeTeamFn?.(sync.savedRoles, sync.catalogue).label
      || (sync.savedRoles ? '已自定义小队' : '系统默认小队');
    hubSummary.textContent = failed ? '暂未读取本机配置'
      : dirty ? '有未保存修改'
      : sync.state === 'loading' ? '正在读取本机配置…'
      : `当前默认：${label}`;
  }

  function syncTeamSummary() {
    syncHubConfig();
    if (!teamSummaryBar || !teamMode) return;
    teamSummaryBar.hidden = false;
    const enabled = Boolean(teamMode.checked);
    const showFallback = enabled && sync.state === 'error' && !teamProfile?.isDirty() && !pendingTeamSubmit;
    if (teamFallbackBox) teamFallbackBox.hidden = !showFallback;
    if (!enabled) {
      teamSummaryTitle.textContent = '改为普通单线工单处理';
      teamSummaryDetail.textContent = '可在下方「补充要求与执行设置」中重新勾选工单团队，或调整单线角色模型。';
      return;
    }
    if (pendingTeamSubmit) {
      const frozenChoices = pendingTeamSubmit.team_roles ?? null;
      const frozenInfo = summarizeTeamFn ? summarizeTeamFn(frozenChoices, sync.catalogue) : {
        label: frozenChoices ? '已冻结自定义小队' : '系统 Codex 默认分工',
        detail: frozenChoices ? '重试将沿用原冻结分工与原请求编号' : '重试将沿用系统 Codex 默认分工与原请求编号',
      };
      teamSummaryTitle.textContent = '待重试未确认工单 · ' + frozenInfo.label;
      teamSummaryDetail.textContent = frozenInfo.detail;
      return;
    }
    let choices = sync.savedRoles;
    let invalid = false;
    try { choices = effectiveTeamChoices(); } catch { invalid = true; }
    const mode = node('#outer-team-review-mode')?.value || '';
    const modeText = REVIEW_MODE_SUMMARY[mode] || REVIEW_MODE_SUMMARY[''];
    if (invalid) {
      teamSummaryTitle.textContent = '由工单团队处理 · 部分小队选项待核对';
      teamSummaryDetail.textContent = '请点击「调整分工」为当前不可用的角色重新选择模型。';
      return;
    }
    if (sync.state === 'loading' && !teamProfile?.isDirty()) {
      teamSummaryTitle.textContent = '由工单团队处理 · 正在读取本机默认小队…';
      teamSummaryDetail.textContent = modeText + ' · 正在同步已保存的分工与可选模型目录。';
      return;
    }
    if (showFallback) {
      if (sync.useSystemDefaultFallback) {
        teamSummaryTitle.textContent = '由工单团队处理 · 本单使用系统 Codex 默认分工';
        teamSummaryDetail.textContent = modeText + ' · 负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra（本单不沿用未同步的本机自定义默认）';
      } else {
        teamSummaryTitle.textContent = '由工单团队处理 · 本机默认小队暂未读取';
        teamSummaryDetail.textContent = '请点击下方「重新同步本机默认小队」，或勾选「本单使用系统 Codex 默认分工」后提交。';
      }
      return;
    }
    const info = summarizeTeamFn ? summarizeTeamFn(choices, sync.catalogue) : {
      label: choices ? '已自定义小队' : '默认小队（Sol / Astra）',
      detail: choices ? '已应用已保存的角色分工' : '负责人、执行者、复核者用 GPT‑6.2 Sol，顾问用 GPT‑6.2 Astra',
    };
    teamSummaryTitle.textContent = '由工单团队处理 · ' + info.label;
    teamSummaryDetail.textContent = modeText + ' · ' + info.detail;
  }

  function syncConsentRecipient() {
    if (!teamConsent) return;
    let choices = pendingTeamSubmit ? (pendingTeamSubmit.team_roles ?? null) : sync.savedRoles;
    if (!pendingTeamSubmit) {
      try { choices = effectiveTeamChoices(); } catch {}
    }
    const recipient = teamRecipient(choices);
    const label = node('#outer-team-consent-label');
    const selectedRefs = localRefPicker?.getSelected?.() || [];
    const refNote = selectedRefs.length ? `（含 ${selectedRefs.length} 份本机只读参考摘录）` : '';
    const title = '允许把本单填写的名称、目标和完成标准' + refNote + '发送给 ' + recipient;
    if (label && label.textContent !== title) {
      teamConsent.checked = false;
      label.textContent = title;
    }
    syncTeamSummary();
  }

  function syncTeamMode() {
    const enabled = Boolean(teamMode?.checked);
    if (!teamMode) return;
    const settings = node('#outer-team-settings');
    const optionsBox = node('#outer-team-options');
    if (settings) settings.hidden = !enabled;
    if (optionsBox) optionsBox.hidden = !enabled;
    teamProfile?.show(enabled);
    syncConsentRecipient();
    const formStatus = node('#task-form-status');
    if (formStatus) formStatus.hidden = enabled;
    const lastWarn = form.querySelector('.create-options > .draft-warning:last-child');
    if (lastWarn) lastWarn.hidden = enabled;
    const hint = node('#outer-team-review-hint');
    if (hint) hint.hidden = node('#outer-team-review-mode')?.value !== 'review_and_decide';
    if (!enabled && teamConsent) teamConsent.checked = false;
    if (teamModelFields) teamModelFields.hidden = enabled;
    for (const id of ['task-mode', 'task-budget']) {
      const ctrl = node('#' + id);
      const lbl = form.querySelector('label[for="' + id + '"]');
      if (ctrl) ctrl.hidden = enabled;
      if (lbl) lbl.hidden = enabled;
    }
    const submitBtn = form.querySelector('[type=submit]');
    if (submitBtn) {
      if (!submitBtn.dataset.defaultText) submitBtn.dataset.defaultText = submitBtn.textContent;
      submitBtn.textContent = enabled ? '提交工单' : submitBtn.dataset.defaultText;
    }
  }

  newRequestBtn?.addEventListener('click', () => {
    if (getWorking()) return;
    submitGeneration += 1;
    clearPendingSubmit(false);
    if (sync.state === 'ready') {
      sync.useSystemDefaultFallback = false;
      if (useSystemDefaultInput) useSystemDefaultInput.checked = false;
    }
    syncConsentRecipient();
    if (intakeStatus) intakeStatus.textContent = '已放弃上次未确认请求，下一次提交将按新工单生成新的请求编号。';
  });

  useSystemDefaultInput?.addEventListener('change', () => {
    sync.useSystemDefaultFallback = Boolean(useSystemDefaultInput.checked);
    if (teamConsent) teamConsent.checked = false;
    formEditVersion += 1;
    clearPendingIfDraftChanged();
    syncConsentRecipient();
    if (intakeStatus) {
      intakeStatus.textContent = sync.useSystemDefaultFallback
        ? '本单已切换为系统 Codex 默认分工，请重新核对资料接收方并勾选发送许可后再提交。'
        : '';
    }
  });

  retrySyncBtn?.addEventListener('click', async () => {
    if (!ensureTeamDefaultsReady) return;
    retrySyncBtn.disabled = true;
    if (intakeStatus) intakeStatus.textContent = '正在重新同步本机默认小队…';
    const wasFallback = sync.useSystemDefaultFallback;
    try {
      const ok = await ensureTeamDefaultsReady({ refresh: true });
      if (ok) {
        if (pendingTeamSubmit) {
          syncConsentRecipient();
          if (intakeStatus) intakeStatus.textContent = '已同步最新本机默认小队（将用于下一张新工单）；当前未确认请求的原分工、接收方与请求编号已保留。';
        } else {
          sync.useSystemDefaultFallback = false;
          if (useSystemDefaultInput) useSystemDefaultInput.checked = false;
          if (wasFallback && teamConsent) teamConsent.checked = false;
          syncConsentRecipient();
          if (intakeStatus) {
            intakeStatus.textContent = wasFallback
              ? '已重新同步本机默认小队，请重新核对分工摘要与发送许可后再提交。'
              : '已重新同步本机默认小队配置。';
          }
        }
      } else {
        syncTeamSummary();
        if (intakeStatus) intakeStatus.textContent = '仍未读取到本机默认小队，可稍后重试，或勾选「本单使用系统 Codex 默认分工」继续建单。';
      }
    } finally {
      retrySyncBtn.disabled = false;
    }
  });

  teamSummaryEdit?.addEventListener('click', async () => {
    const createOptions = form.querySelector('.create-options');
    if (createOptions) createOptions.open = true;
    if (!teamProfile && ensureTeamDefaultsReady) await ensureTeamDefaultsReady({ refresh: true });
    const profileDetails = node('#outer-team-options .team-profile-options');
    if (profileDetails && !profileDetails.hidden) {
      profileDetails.open = true;
      teamProfile?.load();
      profileDetails.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    } else {
      createOptions?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  });

  if (node('#outer-team-profile-anchor')) {
    const defaultPanel = node('#formal-default-team');
    const liveAgents = node('#live-agents');
    if (defaultPanel) {
      defaultPanel.hidden = false;
      if (liveAgents) liveAgents.hidden = true;
    }
    let teamModule = null, teamModuleInFlight = null, teamModuleAttempt = 0;
    const loadTeamModule = () => {
      if (teamModule) return Promise.resolve(teamModule);
      if (teamModuleInFlight) return teamModuleInFlight;
      const modUrl = new URL(assetBase + 'goal_team.js', location.origin);
      if (teamModuleAttempt > 0) modUrl.searchParams.set('retry', String(teamModuleAttempt));
      teamModuleAttempt += 1;
      teamModuleInFlight = importModule(modUrl.href).then(({ mountTeamProfileControl, summarizeTeamChoices }) => {
        summarizeTeamFn = summarizeTeamChoices;
        teamProfile = mountTeamProfileControl(node('#outer-team-profile-anchor'), () => sync.loadOptions(), {
          initial: sync.savedRoles,
          onLoaded: options => sync.adoptServerDefaults(options, 'teamProfile'),
        });
        if (clonedRoles !== undefined) {
          teamProfile.apply(clonedRoles, { edited: true });
          clonedRoles = undefined;
        }
        const defaultTeam = mountTeamProfileControl(node('#formal-default-team-anchor'), () => sync.loadOptions(), {
          initial: sync.savedRoles,
          onLoaded: options => sync.adoptServerDefaults(options, 'defaultTeam'),
          onEditStateChange: syncHubConfig,
          embedded: true,
          async onSave(choices) {
            const result = await sync.saveDefaults(choices);
            if (!pendingTeamSubmit && result.synced) setRequestId(null);
            return result.synced ? result.message : { synced: false, message: result.message };
          },
        });
        defaultTeamControl = defaultTeam;
        defaultTeam.show(true);
        syncTeamMode();
        teamModule = { teamProfile, defaultTeam, resetCache: () => sync.resetCache() };
        return teamModule;
      }).catch(() => null).finally(() => {
        teamModuleInFlight = null;
      });
      return teamModuleInFlight;
    };

    ensureTeamDefaultsReady = async ({ refresh = false } = {}) => {
      const loaded = await loadTeamModule();
      if (!loaded) { sync.state = 'error'; syncTeamSummary(); return false; }
      if (refresh) loaded.resetCache();
      const [opts, defaultOpts] = await Promise.all([
        refresh ? loaded.teamProfile.reload() : loaded.teamProfile.load({ force: true }),
        refresh ? loaded.defaultTeam.reload() : loaded.defaultTeam.load({ force: true }),
      ]);
      if (!opts || !defaultOpts) {
        sync.state = 'error';
        syncTeamSummary();
        return false;
      }
      sync.state = 'ready';
      sync.clearFallbackIfSafe();
      syncConsentRecipient();
      return true;
    };

    hubRetry?.addEventListener('click', async () => {
      if (hubRetry.disabled) return;
      hubRetry.disabled = true;
      try {
        await ensureTeamDefaultsReady({ refresh: true });
      } finally {
        hubRetry.disabled = false;
      }
    });

    const dialogNode = node('#task-dialog');
    if (dialogNode && typeof MutationObserver !== 'undefined') {
      new MutationObserver(() => {
        if (!dialogNode.open) return;
        dialogOpenGen += 1;
        homeQueue?.cancelPendingNavigation?.();
        syncPendingSubmitUI();
        if (pendingTeamSubmit) {
          if (intakeStatus) intakeStatus.textContent = '上次提交结果未确认，已保留原请求编号与内容；勾选发送许可后点「提交工单」将按原请求安全重试，或点击下方按钮放弃原请求。';
          return;
        }
        if (!teamProfile?.isDirty() && !sync.useSystemDefaultFallback) ensureTeamDefaultsReady({ refresh: true });
        else syncTeamSummary();
      }).observe(dialogNode, { attributes: true, attributeFilter: ['open'] });
    }
    ensureTeamDefaultsReady();
  }

  teamMode?.addEventListener('change', () => {
    if (intakeStatus) intakeStatus.textContent = '';
    clearPendingIfDraftChanged();
    syncTeamMode();
  });
  node('#outer-team-review-mode')?.addEventListener('change', () => {
    clearPendingIfDraftChanged();
    syncTeamMode();
  });
  form?.addEventListener('input', event => {
    formEditVersion += 1;
    homeQueue?.cancelPendingNavigation?.();
    if (event.target !== teamConsent) clearPendingIfDraftChanged();
    syncConsentRecipient();
  });
  form?.addEventListener('change', event => {
    formEditVersion += 1;
    if (event.target !== teamConsent) clearPendingIfDraftChanged();
  });
  teamConsent?.addEventListener('change', () => {
    if (teamConsent.checked && intakeStatus?.textContent.startsWith('请先勾选')) intakeStatus.textContent = '';
  });
  for (const name of ['name', 'goal', 'acceptance']) {
    form?.elements?.[name]?.addEventListener('input', () => { if (teamConsent) teamConsent.checked = false; });
  }
  node('#task-dialog')?.addEventListener('close', () => {
    if (teamConsent) {
      teamConsent.checked = false;
      if (!pendingTeamSubmit && intakeStatus) intakeStatus.textContent = '';
    }
  });
  form?.addEventListener('reset', () => setTimeout(() => {
    clearPendingSubmit(false);
    clonedRoles = undefined;
    localRefPicker?.clear?.();
    teamProfile?.apply(sync.savedRoles);
    syncTeamMode();
  }, 0));

  const templateAnchor = node('#outer-template-bar');
  if (templateAnchor && form) {
    const templateStore = createTemplateStore({ request: canaryRequest, config, storage });
    templateBar = mountTemplateBar({
      container: templateAnchor,
      form,
      store: templateStore,
      onApplied: () => {
        formEditVersion += 1;
        if (teamConsent) teamConsent.checked = false;
        clearPendingIfDraftChanged();
        syncTeamMode();
      },
    });
  }

  const localRefsAnchor = node('#outer-local-refs-anchor');
  if (localRefsAnchor) {
    localRefPicker = mountLocalRefPicker({
      container: localRefsAnchor,
      request: canaryRequest,
      config,
      idPrefix: 'outer-create-ref',
      onChange: () => {
        formEditVersion += 1;
        if (teamConsent) teamConsent.checked = false;
        clearPendingIfDraftChanged();
        syncConsentRecipient();
      },
    });
  }

  const statsAnchor = node('#formal-team-stats-anchor');
  if (statsAnchor && canaryRequest) {
    teamStatsPanel = mountTeamStatsPanel({
      container: statsAnchor,
      request: canaryRequest,
      config,
      getDefaultsVersion: () => sync.savedVersion ?? sync.editorVersion ?? 0,
      onDefaultsChanged: result => {
        if (result && 'saved_defaults' in result) {
          sync.resetCache();
          sync.applyAuthoritativeDefaults(result.saved_defaults ?? null, result.saved_defaults_version, {
            mode: 'save',
            authoritative: true,
          });
          defaultTeamControl?.apply?.(result.saved_defaults ?? null, { edited: false, synced: true });
          syncHubConfig();
          syncTeamSummary();
          syncConsentRecipient();
        }
      },
      confirmFn,
    });
  }

  function openWithClone(cloneConfig) {
    if (!cloneConfig || !form) return;
    if (pendingTeamSubmit) {
      showModal('#task-dialog');
      if (intakeStatus) intakeStatus.textContent = '上一单结果待确认，请先重试原请求或选择放弃，再按同配置建单。';
      return;
    }
    clearPendingSubmit(true);
    localRefPicker?.clear?.();
    if (teamMode) teamMode.checked = true;
    if (form.elements.name) form.elements.name.value = cloneConfig.name || '';
    if (form.elements.goal) form.elements.goal.value = cloneConfig.goal || '';
    if (form.elements.acceptance) form.elements.acceptance.value = cloneConfig.acceptance || '';
    const modeSelect = node('#outer-team-review-mode');
    if (modeSelect) modeSelect.value = cloneConfig.team_review_mode || '';
    const roles = cloneConfig.team_roles ?? null;
    if (teamProfile) teamProfile.apply(roles, { edited: true });
    else clonedRoles = roles;
    if (teamConsent) teamConsent.checked = false;
    formEditVersion += 1;
    syncTeamMode();
    showModal('#task-dialog');
    if (intakeStatus) intakeStatus.textContent = '已按原工单配置填入表单，请核对后重新勾选发送许可再提交。';
  }

  async function buildSubmitBody({ synthetic, submitter }) {
    if (synthetic) {
      const fixture = submitter.id === 'outer-team-canary-submit' ? 'goal-team-brief-v1' : 'filename-index-v2';
      return { workflow: 'outer', fixture };
    }
    if (pendingTeamSubmit) {
      // 首次提交结果未确认时，重试必须沿用已冻结的完整请求体与原请求编号，防止跨窗口同步默认小队覆盖原单分工。
      return pendingTeamSubmit;
    }
    const submitVersion = formEditVersion;
    const explicitSystemDefault = Boolean(sync.useSystemDefaultFallback && !teamProfile?.isDirty());
    if (!teamProfile?.isDirty() && !explicitSystemDefault) {
      let beforeDigest = 'invalid';
      try { beforeDigest = JSON.stringify(effectiveTeamChoices()); } catch {}
      const wasReady = sync.state === 'ready';
      if (ensureTeamDefaultsReady) await ensureTeamDefaultsReady({ refresh: true });
      if (formEditVersion !== submitVersion) {
        throw Error('同步默认小队期间表单内容有变化，已保留草稿，请核对后重新提交。');
      }
      if (sync.state !== 'ready' && !teamProfile?.isDirty()) {
        syncTeamSummary();
        throw Error('暂未读取到本机默认小队配置，请点击「重新同步本机默认小队」，或勾选「本单使用系统 Codex 默认分工」确认后再提交。');
      }
      const afterDigest = JSON.stringify(effectiveTeamChoices());
      syncConsentRecipient();
      if (!teamConsent?.checked) {
        throw Error('已同步本机默认小队，资料接收方已更新，请重新核对并勾选发送许可后再提交。');
      }
      if (wasReady && beforeDigest !== afterDigest) {
        throw Error('本机默认小队已在其他窗口更新，请核对最新分工摘要后再点击提交。');
      }
    } else if (explicitSystemDefault) {
      syncConsentRecipient();
      if (!teamConsent?.checked) {
        throw Error('本单已切换为系统 Codex 默认分工，请重新核对资料接收方并勾选发送许可后再提交。');
      }
    }
    if (formEditVersion !== submitVersion) {
      throw Error('表单内容已变更，请核对后重新提交。');
    }
    const name = form.elements.name.value.trim();
    const rawGoal = form.elements.goal.value.trim();
    if (!rawGoal) throw Error('请填写希望完成的目标。');
    const refBlock = localRefPicker?.formatBlock?.() || '';
    const goal = refBlock ? `${rawGoal}\n\n${refBlock}` : rawGoal;
    if (Array.from(goal).length > 6000) throw Error('目标与参考摘录合计超过 6000 字，请缩短目标或取消勾选部分参考文件。');
    const acceptance = form.elements.acceptance.value.trim();
    let reqId = getRequestId();
    if (!reqId) {
      reqId = crypto.randomUUID();
      setRequestId(reqId);
    }
    const choices = explicitSystemDefault ? null : effectiveTeamChoices();
    const needsCodex = teamUsesCodex(choices);
    const needsGoogle = teamUsesAntigravity(choices);
    const body = {
      workflow: 'outer',
      name: name || Array.from(rawGoal).slice(0, 80).join(''),
      goal,
      acceptance,
      request_id: reqId,
    };
    if (needsCodex) body.allow_model_input = true;
    const mode = node('#outer-team-review-mode')?.value || '';
    if (mode) body.team_review_mode = mode;
    if (choices) body.team_roles = choices;
    if (needsGoogle) body.allow_antigravity_input = true;
    pendingTeamSubmit = JSON.parse(JSON.stringify(body));
    pendingTeamDraft = currentTeamDraft();
    return body;
  }

  async function handleSubmit(event) {
    const team = Boolean(teamMode?.checked);
    const synthetic = ['outer-canary-submit', 'outer-team-canary-submit'].includes(event.submitter?.id);
    if (!team && !synthetic) return false;
    if (!synthetic && !teamConsent?.checked) {
      if (intakeStatus) intakeStatus.textContent = '请先勾选发送许可，再提交团队工单。';
      teamConsent?.focus();
      return true;
    }
    setWorking(true);
    const mySubmitGen = ++submitGeneration;
    syncPendingSubmitUI();
    if (intakeStatus) intakeStatus.textContent = '正在提交工单…';
    const submitter = event.submitter || form.querySelector('[type=submit]');
    if (submitter) submitter.disabled = true;
    try {
      const body = await buildSubmitBody({ synthetic, submitter });
      const postEditVersion = formEditVersion;
      const postDialogGen = dialogOpenGen;
      const postNavToken = homeQueue?.navToken?.() ?? null;
      const result = await canaryRequest('/api/tasks', body);
      if (mySubmitGen !== submitGeneration) return true;
      const hasTicket = typeof result.ticket_id === 'string' && result.ticket_id.length > 0;
      const hasEvent = typeof result.event_id === 'string' && result.event_id.length > 0;
      if (!hasTicket && !hasEvent) {
        throw Error('登记回执缺少工单或事件编号，已保留原草稿与请求编号，请重试或刷新核对。');
      }
      const navChanged = postNavToken !== null && homeQueue?.navToken?.() !== postNavToken;
      const staleModalOrDraft = formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen;
      const showStaleReceipt = prefix => {
        if (!intakeStatus) return;
        const target = new URL('/workbench', location.origin);
        if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
        else target.searchParams.set('outer_event', result.event_id);
        const ref = result.ticket_id || result.event_id || '';
        const link = document.createElement('a');
        link.href = target.href;
        link.textContent = '查看工单（' + ref + '）';
        intakeStatus.replaceChildren(document.createTextNode(prefix), link);
      };
      if (synthetic) {
        if (staleModalOrDraft || navChanged) {
          if (navChanged) homeQueue?.notifyDeferredResult?.(result);
          if (staleModalOrDraft || node('#task-dialog')?.open) showStaleReceipt('合成试单已登记，当前视图与草稿已保留：');
          return true;
        }
        if (!pendingTeamSubmit) node('#task-dialog')?.close();
        if (homeQueue?.openTeamResult) {
          await homeQueue.openTeamResult(result, {
            expectedToken: postNavToken,
            shouldAbort: () => Boolean(node('#task-dialog')?.open || formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen),
          });
        } else {
          const target = new URL('/workbench', location.origin);
          if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
          else target.searchParams.set('outer_event', result.event_id);
          location.assign(target);
        }
        return true;
      }
      if (pendingTeamSubmit?.request_id === body.request_id) {
        setRequestId(null);
        pendingTeamSubmit = null;
        pendingTeamDraft = null;
      }
      if (staleModalOrDraft) {
        syncPendingSubmitUI();
        if (navChanged) homeQueue?.notifyDeferredResult?.(result);
        showStaleReceipt('上一条工单已登记，当前弹窗与草稿已保留：');
        return true;
      }
      sync.useSystemDefaultFallback = false;
      if (useSystemDefaultInput) useSystemDefaultInput.checked = false;
      syncPendingSubmitUI();
      node('#task-dialog')?.close();
      form.reset();
      syncTeamMode();
      if (navChanged) {
        homeQueue?.notifyDeferredResult?.(result);
        return true;
      }
      if (homeQueue?.openTeamResult) {
        await homeQueue.openTeamResult(result, {
          expectedToken: postNavToken,
          shouldAbort: () => Boolean(node('#task-dialog')?.open || formEditVersion !== postEditVersion || dialogOpenGen !== postDialogGen),
        });
      } else {
        const target = new URL('/workbench', location.origin);
        if (result.ticket_id) target.searchParams.set('goal', result.ticket_id);
        else target.searchParams.set('outer_event', result.event_id);
        location.assign(target);
      }
      return true;
    } catch (error) {
      if (mySubmitGen === submitGeneration && intakeStatus) intakeStatus.textContent = error.message;
      return true;
    } finally {
      setWorking(false);
      if (submitter) submitter.disabled = false;
      syncPendingSubmitUI();
    }
  }

  function handleNewParam() {
    const newParam = new URLSearchParams(location.search).get('new');
    if (newParam === null) return;
    const clean = new URL(location.href);
    clean.searchParams.delete('new');
    history.replaceState(history.state, '', clean);
    showModal('#task-dialog');
    if (newParam === 'plain' && teamMode) {
      teamMode.checked = false;
      syncTeamMode();
    }
  }

  syncTeamMode();

  return {
    handleSubmit,
    handleNewParam,
    openWithClone,
    syncTeamMode,
    syncTeamSummary,
    syncConsentRecipient,
    buildSubmitBody,
    sync,
    refreshStats: () => teamStatsPanel?.load?.(),
    refreshTemplates: () => templateBar?.refresh?.(),
    getPendingSubmit: () => pendingTeamSubmit,
    setPendingSubmitForTest: val => { pendingTeamSubmit = val; syncPendingSubmitUI(); },
    setEnsureReadyForTest: fn => { ensureTeamDefaultsReady = fn; },
  };
}
