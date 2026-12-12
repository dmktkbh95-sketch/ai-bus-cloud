import {allowedSites,openHandoff,finishHandoff,cancelHandoff} from './site-handoff.mjs';

const KEY='haru:mock-site-handoff:v1';
const PAGE='./site-handoff.html';
const route=new URLSearchParams(location.search);
const loginSite=route.get('mock-login');
const title=document.getElementById('title');
const status=document.getElementById('status');
const actions=document.getElementById('actions');
const set = data => sessionStorage.setItem(KEY, JSON.stringify(data));
const get = () => JSON.parse(sessionStorage.getItem(KEY) || 'null');
function button(label,callback) {
  const b=document.createElement('button');
  b.type='button';
  b.textContent=label;
  b.onclick=()=>{try{callback();}catch{status.textContent='모의 작업을 저장할 수 없어요.';}};
  actions.append(b);
}
function begin(site) {
  set(openHandoff({site,taskId:crypto.randomUUID(),nonce:crypto.randomUUID(),now:Date.now()}));
  location.assign(PAGE+'?mock-login='+encodeURIComponent(site));
}
function outcome(site,value) {
  const flow=get();
  if (flow?.site!==site || flow.state!=='waiting_login') { render(); return; }
  set(finishHandoff(flow,{site,taskId:flow.taskId,nonce:flow.nonce,outcome:value},Date.now()));
  location.replace(PAGE);
}
function render() {
  actions.replaceChildren();
  let flow=get();
  const checked=finishHandoff(flow,null,Date.now());
  if (checked!==flow) { set(checked); flow=checked; }
  const site=flow && Object.hasOwn(allowedSites,flow.site) ? allowedSites[flow.site] : null;
  if (loginSite!==null) {
    title.textContent=site && loginSite===flow.site ? site.label : '모의 로그인';
    if (!site || loginSite!==flow.site || flow.state!=='waiting_login') {
      status.textContent='현재 작업과 일치하는 로그인 요청이 없어요.';
      button('작업 카드로 돌아가기',()=>location.replace(PAGE));
      return;
    }
    status.textContent='로그인 결과를 모의로 선택해요. 계정 정보는 입력하지 않아요.';
    button('모의 로그인 성공',()=>outcome(loginSite,'authenticated'));
    button('로그인 취소',()=>outcome(loginSite,'cancelled'));
    return;
  }
  title.textContent=site ? site.task : '사이트 선택';
  if (site && flow.state==='waiting_login') {
    status.textContent='모의 로그인 대기 중';
    button('로그인 화면 열기',()=>location.assign(PAGE+'?mock-login='+encodeURIComponent(flow.site)));
    button('작업 취소',()=>{set(cancelHandoff(flow));render();});
  } else if (site && flow.state==='review_required') {
    status.textContent='모의 로그인 확인 · 원래 작업의 승인 대기. 외부 작업은 실행되지 않았어요.';
  } else if (site && flow.state==='expired') {
    status.textContent='로그인 요청이 만료됐어요. 새로 선택해 주세요.';
  } else if (site && flow.state==='cancelled') {
    status.textContent='모의 로그인을 취소했어요.';
  } else {
    status.textContent='같은 방식으로 두 종류의 사이트를 시험해 볼 수 있어요.';
  }
  if (flow?.state!=='waiting_login') for (const [key,entry] of Object.entries(allowedSites)) button(entry.label,()=>begin(key));
}
try {
  render();
  addEventListener('pageshow',render);
} catch {
  status.textContent='이 브라우저에서 모의 작업을 불러올 수 없어요.';
}
