// Persist connection preferences only. Server is authoritative for private data.
const KEY = 'haru.settings.v02';
export function uid() { return 'conv_' + crypto.randomUUID().replaceAll('-',''); }
export function load() {
  const defaults = {serverUrl:'', localModel:'qwen2.5:7b-instruct', conversationId:uid()};
  try { const s=JSON.parse(localStorage.getItem(KEY)); if (!s || typeof s !== 'object') return defaults;
    for (const k of Object.keys(defaults)) if (typeof s[k] === 'string' && s[k].length <= 300) defaults[k]=s[k];
  } catch (_) {}
  return defaults;
}
export function save(s) { localStorage.setItem(KEY, JSON.stringify({serverUrl:s.serverUrl, localModel:s.localModel, conversationId:s.conversationId})); }
export function clear() { localStorage.removeItem(KEY); localStorage.removeItem('haru.state.v1'); }
