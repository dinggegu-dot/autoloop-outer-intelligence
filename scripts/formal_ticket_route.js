(() => {
  // 旧工作台启动时会把非页面锚点改成 #tasks。先把团队工单章节移入原有的查询参数。
  const url = new URL(location.href);
  const section = url.hash.slice(1);
  const ticketSections = new Set([
    'mission', 'decision', 'scope', 'criteria', 'budget', 'progress',
    'checks', 'artifacts', 'blind-review', 'continue', 'versions',
    'feedback', 'revisions', 'outer-history', 'timeline', 'decisions',
  ]);
  if (!(url.searchParams.has('goal') || url.searchParams.has('outer_event')) || !ticketSections.has(section)) return;
  if (!url.searchParams.get('goal_panel')) url.searchParams.set('goal_panel', section);
  url.hash = 'tasks';
  history.replaceState(history.state, '', url);
})();
