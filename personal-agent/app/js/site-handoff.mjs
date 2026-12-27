// Mock-only state. Browser storage and callbacks are not production authorization.
export const allowedSites = Object.freeze({
  jobs: Object.freeze({label:'모의 채용 사이트', task:'지원 초안 검토'}),
  shop: Object.freeze({label:'모의 쇼핑몰', task:'장바구니 검토'}),
});
const TTL = 5 * 60 * 1000;
const id = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,80}$/.test(value);
const clock = value => Number.isSafeInteger(value) && value >= 0 && value <= Number.MAX_SAFE_INTEGER-TTL;
const known = site => typeof site === 'string' && Object.hasOwn(allowedSites,site);
export function openHandoff({site,taskId,nonce,now}) {
  if (!known(site) || !id(taskId) || !id(nonce) || !clock(now)) throw new Error('invalid mock handoff');
  return {site,taskId,nonce,openedAt:now,expiresAt:now+TTL,state:'waiting_login',canExecute:false};
}
export function finishHandoff(flow,notice,now) {
  if (flow?.state !== 'waiting_login' || !clock(now) || now<flow.openedAt) return flow;
  if (now>=flow.expiresAt) return {...flow,state:'expired'};
  if (notice?.site!==flow.site || notice.taskId!==flow.taskId || notice.nonce!==flow.nonce) return flow;
  if (notice.outcome==='authenticated') return {...flow,state:'review_required'};
  if (notice.outcome==='cancelled') return cancelHandoff(flow);
  return flow;
}
export function cancelHandoff(flow) {
  return flow?.state==='waiting_login' ? {...flow,state:'cancelled'} : flow;
}
