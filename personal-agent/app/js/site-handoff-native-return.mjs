// A Capacitor return is only a wake signal. It cannot establish authentication
// or authorize an action. The caller owns the server-side status check.
function exactHttpsUrl(raw) {
  if (typeof raw !== 'string' || !raw.startsWith('https://') ||
      /[\\\s?#]/u.test(raw)) return null;
  try {
    const url = new URL(raw);
    return !url.username && !url.password && url.href === raw ? url.href : null;
  } catch { return null; }
}

export function makeReturnWake({returnUrl, getPending, refreshFromServer}) {
  const expected = exactHttpsUrl(returnUrl);
  if (!expected) throw new TypeError('Configured return URL must be a canonical HTTPS URL without query or fragment');
  const active = new Set();
  return async ({url} = {}) => {
    if (exactHttpsUrl(url) !== expected) return false;
    const pending = getPending();
    if (pending?.state !== 'waiting_login' || typeof pending.requestId !== 'string' ||
        !pending.requestId || active.has(pending.requestId)) return false;
    const {requestId} = pending;
    active.add(requestId);
    try {
      await refreshFromServer(requestId);
      return true;
    } finally { active.delete(requestId); }
  };
}

export async function registerReturnWake(app, onReturn, onCheckError = () => {}) {
  const handle = result => Promise.resolve().then(() => onReturn(result)).catch(onCheckError);
  // Register warm-start notifications before checking the cold-start URL.
  const listener = await app.addListener('appUrlOpen', handle);
  try {
    const opening = await app.getLaunchUrl();
    if (opening) await handle(opening);
  } catch (error) {
    await listener.remove();
    throw error;
  }
  return () => listener.remove();
}
