// 团队工单实时进度流客户端：使用 EventSource（SSE）替代高频盲轮询，断线自动退避重连并允许平滑降级。

export function formatElapsedSeconds(seconds) {
  const value = Math.max(0, Math.floor(Number(seconds) || 0));
  const hours = Math.floor(value / 3600);
  const mins = Math.floor((value % 3600) / 60);
  const secs = value % 60;
  const pad = n => String(n).padStart(2, '0');
  if (hours > 0) return `${hours}:${pad(mins)}:${pad(secs)}`;
  return `${pad(mins)}:${pad(secs)}`;
}

export function buildStreamUrl(baseEndpoint, ticketId = '') {
  const base = baseEndpoint || '/api/outer/stream';
  if (!ticketId) return base;
  const sep = base.includes('?') ? '&' : '?';
  return `${base}${sep}ticket_id=${encodeURIComponent(ticketId)}`;
}

export function outerSnapshotKey(snapshot) {
  // 计时由界面自己的时钟推进，服务端的秒数变化本身不需要重读工单。
  return JSON.stringify(snapshot, (key, value) =>
    key === 'role_elapsed_seconds' || key === 'total_elapsed_seconds' ? undefined : value);
}

export function createOuterStreamClient({
  baseEndpoint = '/api/outer/stream',
  onSnapshot = () => {},
  onStateChange = () => {},
  onError = () => {},
  eventSourceCtor = typeof EventSource === 'function' ? EventSource : null,
} = {}) {
  let source = null;
  let ticketId = '';
  let active = false;
  let connected = false;
  let retryTimer = null;
  let retryAttempt = 0;

  function setState(nextConnected, stateLabel) {
    connected = nextConnected;
    onStateChange({ connected, state: stateLabel, ticketId });
  }

  function clearRetry() {
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
  }

  function closeSource() {
    clearRetry();
    if (source) {
      try { source.close(); } catch {}
      source = null;
    }
    setState(false, active ? 'reconnecting' : 'closed');
  }

  function scheduleReconnect() {
    if (!active || retryTimer !== null) return;
    const delay = Math.min(12000, 1500 * Math.pow(2, Math.min(retryAttempt, 3)));
    retryAttempt += 1;
    retryTimer = setTimeout(() => {
      retryTimer = null;
      if (active) connect();
    }, delay);
    retryTimer?.unref?.();
  }

  function connect() {
    closeSource();
    if (!active || !eventSourceCtor) {
      setState(false, 'unsupported');
      return;
    }
    const url = buildStreamUrl(baseEndpoint, ticketId);
    setState(false, 'connecting');
    try {
      const es = new eventSourceCtor(url, { withCredentials: true });
      source = es;
      es.addEventListener('open', () => {
        if (source !== es) return;
        retryAttempt = 0;
        setState(true, 'open');
      });
      es.addEventListener('snapshot', event => {
        if (source !== es) return;
        retryAttempt = 0;
        if (!connected) setState(true, 'open');
        try {
          const payload = JSON.parse(event.data);
          onSnapshot(payload, ticketId);
        } catch (err) {
          onError(err);
        }
      });
      es.addEventListener('error', event => {
        if (source !== es) return;
        try { es.close(); } catch {}
        source = null;
        setState(false, 'fallback');
        onError(event);
        scheduleReconnect();
      });
    } catch (err) {
      source = null;
      setState(false, 'fallback');
      onError(err);
      scheduleReconnect();
    }
  }

  return {
    start(initialTicketId = '') {
      const normalized = initialTicketId || '';
      if (active && normalized === ticketId) return;
      ticketId = normalized;
      active = true;
      retryAttempt = 0;
      connect();
    },
    stop() {
      active = false;
      closeSource();
    },
    setTicket(nextTicketId = '') {
      const normalized = nextTicketId || '';
      if (normalized === ticketId) return;
      ticketId = normalized;
      retryAttempt = 0;
      if (active) connect();
    },
    isConnected() {
      return connected;
    },
    getTicketId() {
      return ticketId;
    },
  };
}
