// 统一 HTTP/CSRF 会话续期与响应校验客户端，供独立工作台与正式灰度工作台共用。

const ARRAY_ALLOWED_ENDPOINTS = new Set(['/api/outer/calls', '/api/outer-canary/calls']);

export function createApiClient({
  getCsrf = () => '',
  setCsrf = () => {},
  renewSession = null,
  fetchImpl = (...args) => fetch(...args),
  fallbackError = '操作未确认，请刷新核对',
} = {}) {
  async function refreshSession() {
    if (typeof renewSession === 'function') {
      const next = await renewSession();
      if (typeof next === 'string' && next) setCsrf(next);
      return getCsrf();
    }
    const sRes = await fetchImpl('/api/session', { cache: 'no-store', credentials: 'same-origin' });
    if (!sRes.ok) return '';
    let sData = null;
    try { sData = await sRes.json(); } catch {}
    if (sData?.csrf) {
      setCsrf(sData.csrf);
      return sData.csrf;
    }
    return '';
  }

  async function request(path, body, { signal } = {}) {
    const isPost = body !== undefined;
    const send = async () => {
      if (isPost) {
        if (!getCsrf()) await refreshSession();
        return fetchImpl(path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Odyssey-CSRF': getCsrf() || '' },
          body: JSON.stringify(body),
          credentials: 'same-origin',
        });
      }
      signal?.throwIfAborted();
      return fetchImpl(path, { cache: 'no-store', credentials: 'same-origin', signal });
    };

    let response = await send();
    if (response.status === 403 && path !== '/api/session') {
      setCsrf('');
      const renewed = await refreshSession();
      if (renewed || typeof renewSession === 'function') {
        response = await send();
      }
    }

    let payload = null;
    let parseFailed = false;
    try { payload = await response.json(); } catch { parseFailed = true; }

    if (!response.ok) {
      const error = new Error(payload?.error || fallbackError);
      error.status = response.status;
      error.payload = payload;
      throw error;
    }

    const cleanPath = String(path || '').split('?', 1)[0];
    const allowArray = ARRAY_ALLOWED_ENDPOINTS.has(cleanPath);
    if (parseFailed || !payload || typeof payload !== 'object' || (!allowArray && Array.isArray(payload))) {
      throw new Error('服务器响应未完整送达，操作结果待核对，已保留原草稿，请重试或刷新核对。');
    }
    return payload;
  }

  return { request, refreshSession };
}
