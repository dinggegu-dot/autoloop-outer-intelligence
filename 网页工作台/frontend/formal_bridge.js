// 正式工作台单入口桥接模块：供遗留 tasks.js 以极简回调对象挂载全部正式灰度能力（零字符串拼接）。

import { createApiClient } from './api.js';
import { ENTRY_CONFIG } from './entry_config.js';
import { mountFormalShellDom } from './formal_dom.js';
import { mountFormalIntake } from './formal_intake.js';
import { mountFormalGoalQueue } from './home_queue.js';
import { ordinaryHomeList, projectFormalOrdinaryDecisions } from './ticket_projection.js';

export { ordinaryHomeList, projectFormalOrdinaryDecisions };

export function mountFormalWorkbench(host, config = ENTRY_CONFIG) {
  if (!document.querySelector('#outer-goal-team')) return null;

  mountFormalShellDom(document);

  const api = createApiClient({
    getCsrf: host.getCsrf,
    setCsrf: host.setCsrf,
    renewSession: host.renewSession,
  });
  const canaryRequest = (path, body) => api.request(path, body);

  let intake = null;
  const homeQueue = mountFormalGoalQueue(
    document.getElementById('formal-home-decisions'),
    document.getElementById('formal-goal-home'),
    host.renewSession,
    host.openSection,
    {
      stageRoot: document.getElementById('formal-goal-stage'),
      openNewTicket: () => host.showModal('#task-dialog'),
      onCloneTicket: cfg => intake?.openWithClone?.(cfg),
      canaryRequest,
      onSearchChange: () => { if (host.hasState()) host.render(); },
      clearOrdinaryFocus: () => {
        if (host.getLinkedTask()) {
          host.clearTaskFocus();
          if (host.hasState()) host.render();
        }
      },
      navigateView: host.navigate,
      config,
    },
  );

  intake = mountFormalIntake({
    form: host.form,
    canaryRequest,
    homeQueue,
    getWorking: host.getWorking,
    setWorking: host.setWorking,
    getRequestId: host.getRequestId,
    setRequestId: host.setRequestId,
    showModal: host.showModal,
    config,
  });

  return {
    homeQueue,
    canaryRequest,
    handleSubmit: intake.handleSubmit,
    syncTeamMode: intake.syncTeamMode,
    hasPendingSubmit: () => Boolean(intake.getPendingSubmit()),
    projectOrdinaryDecisions: projectFormalOrdinaryDecisions,
    ordinaryHomeList,
    start() {
      homeQueue?.initRoute();
      intake.handleNewParam();
    },
  };
}
