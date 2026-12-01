/** Restore discovery only from the app's authenticated token, never from a hint. */
export function startBrowserSessionSync(url: string, readAccessToken: () => string | null) {
  let stopped = false;
  let pending: AbortController | undefined;
  const synchronize = async () => {
    const access = readAccessToken();
    if (stopped || pending || !access) return;
    const controller = new AbortController();
    pending = controller;
    const timeout = window.setTimeout(() => controller.abort(), 5000);
    try {
      await fetch(url, {
        method: 'POST', credentials: 'include', cache: 'no-store', redirect: 'error',
        headers: { Authorization: `Bearer ${access}` }, signal: controller.signal,
      });
    } catch {
      // Discovery failure must not log out the app or refresh a signed-out token.
    } finally {
      window.clearTimeout(timeout);
      pending = undefined;
    }
  };
  const visible = () => { if (document.visibilityState === 'visible') void synchronize(); };
  window.addEventListener('focus', visible);
  window.addEventListener('pageshow', visible);
  window.addEventListener('online', visible);
  document.addEventListener('visibilitychange', visible);
  void synchronize();
  return () => {
    stopped = true;
    pending?.abort();
    window.removeEventListener('focus', visible);
    window.removeEventListener('pageshow', visible);
    window.removeEventListener('online', visible);
    document.removeEventListener('visibilitychange', visible);
  };
}
