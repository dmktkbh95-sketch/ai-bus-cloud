// HARU runtime: local model only, no cloud fallback.
export const OLLAMA_DEFAULT_MODEL = 'qwen2.5:7b-instruct';
let token = '';
export function setToken(value) { token = String(value || '').trim(); }
export function resolveBase(raw, origin = location.origin) {
  const value = String(raw || '').trim();
  if (!value) {
    const u = new URL(origin);
    if (u.protocol !== 'https:' && !(u.protocol === 'http:' && ['127.0.0.1','[::1]','localhost'].includes(u.hostname))) throw Error('개인 HTTPS 서버를 입력하세요.');
    return u.origin;
  }
  const u = new URL(value);
  if (u.username || u.password || u.search || u.hash || u.pathname !== '/') throw Error('서버 origin만 입력하세요.');
  const loopback = ['127.0.0.1', '[::1]', 'localhost'].includes(u.hostname);
  if (u.protocol !== 'https:' && !(u.protocol === 'http:' && loopback && u.origin === origin)) throw Error('원격 서버는 HTTPS만 허용합니다.');
  return u.origin;
}
export async function request(base, path, method = 'GET', body, ms = 20000, authToken = token) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const headers = {accept: 'application/json'};
    if (authToken) headers['X-Haru-Token'] = authToken;
    if (body !== undefined) headers['content-type'] = 'application/json';
    const res = await fetch(resolveBase(base) + path, {method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal, redirect: 'error', cache: 'no-store'});
    const data = await res.json();
    if (!res.ok) { const err = Error(typeof data.error === 'string' ? data.error.slice(0,300) : 'HTTP ' + res.status); err.status = res.status; throw err; }
    if (!data || data.ok !== true) throw Error('응답 형식 오류');
    return data;
  } finally { clearTimeout(timer); }
}
export function health(base, candidateToken = token) { return request(base, '/api/health', 'GET', undefined, 8000, candidateToken); }
export async function localDeviceStatus(base) {
  const origin=location.origin, target=new URL(resolveBase(base));
  if(!token||target.origin!==origin||!['127.0.0.1','[::1]','localhost'].includes(target.hostname))
    throw Error('이 맥의 인증된 로컬 화면에서만 상태를 조회할 수 있어요.');
  const data=await request(target.origin,'/api/local-device/status','GET',undefined,8000);
  const fields=['ok','pairing','monitor','accessibility','screenRecording','focus','remoteActionsEnabled','executionAuthorized'];
  const bound=data.pairing==='bound',fresh=data.monitor==='fresh';
  if(Object.keys(data).length!==fields.length||!fields.every(k=>Object.hasOwn(data,k))||
     !['bound','unavailable','not_configured'].includes(data.pairing)||
     !['fresh','unavailable','stale','stopped'].includes(data.monitor)||
     data.remoteActionsEnabled!==false||data.executionAuthorized!==false||
     (!bound&&data.monitor!=='unavailable')||
     (fresh?(!bound||typeof data.accessibility!=='boolean'||typeof data.screenRecording!=='boolean'||
       data.focus!==(data.accessibility?'permission_ready':'permission_required')):
       (data.accessibility!==null||data.screenRecording!==null||data.focus!=='unavailable')))
    throw Error('기기 상태 응답 형식 오류');
  return data;
}

export function chatComplete({serverUrl, message, conversationId, localModel}) {
  return request(serverUrl, '/api/chat', 'POST', {message, conversationId, provider: 'ollama', model: localModel || OLLAMA_DEFAULT_MODEL}, 200000);
}
export function jobs(base) { return request(base, '/api/jobs'); }
function validateGoal(g){
  const bounded=(x,n)=>typeof x==='string'&&x.length>0&&[...x].length<=n;
  if(!g||typeof g.id!=='string'||!/^[a-f0-9]{32}$/.test(g.id)||!bounded(g.title,160)||!bounded(g.createdAt,80)||
     !Array.isArray(g.steps)||!g.steps.length||g.steps.length>12||!g.steps.every(s=>s&&bounded(s.title,200)&&(s.evidence===null||bounded(s.evidence,500)))||
     !Number.isSafeInteger(g.revision)||g.revision<0||g.revision>g.steps.length||g.executionAuthorized!==false||g.independentlyVerified!==false||
     g.steps.some((s,i)=>(s.evidence!==null)!==(i<g.revision))||g.nextStep!==(g.revision===g.steps.length?null:g.revision)||
     g.state!==(g.nextStep===null?'completed':'in_progress'))throw Error('목표 응답 오류');
  return g;
}
export async function listGoals(base){const data=await request(base,'/api/goals');if(!Array.isArray(data.goals)||data.goals.length>50)throw Error('목표 목록 오류');const rows=data.goals.map(validateGoal);if(new Set(rows.map(g=>g.id)).size!==rows.length)throw Error('목표 목록 오류');return rows;}
export async function saveGoal(base,payload){const data=await request(base,'/api/goals','POST',payload);const goal=validateGoal(data.goal);if(goal.id!==payload.requestId||goal.title!==payload.title||JSON.stringify(goal.steps.map(s=>s.title))!==JSON.stringify(payload.steps))throw Error('목표 저장 확인 오류');return goal;}
export async function finishGoalStep(base,payload){const data=await request(base,'/api/goals/complete-step','POST',payload);const goal=validateGoal(data.goal);if(goal.id!==payload.goalId||goal.revision!==payload.revision+1||goal.steps[payload.step]?.evidence!==payload.evidence)throw Error('단계 저장 확인 오류');return goal;}
export function memories(base) { return request(base, '/api/memories'); }
export function messages(base, id) { return request(base, '/api/conversations/' + encodeURIComponent(id) + '/messages'); }
export async function searchConversationSources(base, query, role) {
  const q=typeof query==='string'?query.trim():'';
  if (!q || q.length>200 || !['user','assistant'].includes(role)) throw Error('검색어와 발언자를 확인하세요.');
  const data=await request(base,'/api/conversations/search?'+new URLSearchParams({q,role}));
  if (data.roleFilter!==role || !Array.isArray(data.results) || data.results.length>50 ||
      data.count!==data.results.length || !data.results.every(item=>item && item.role===role &&
        typeof item.conversationId==='string' && item.conversationId.length<=64 &&
        Number.isSafeInteger(item.messageId) && item.messageId>0 &&
        typeof item.snippet==='string' && item.snippet.length<=1024 &&
        typeof item.conversationTitle==='string' && item.conversationTitle.length<=200 &&
        typeof item.createdAt==='string' && item.createdAt.length<=100)) throw Error('검색 응답을 확인할 수 없어요.');
  return data;
}

export async function readConversationSource(base,item) {
  if (!item || typeof item.conversationId!=='string' || !/^[A-Za-z0-9_-]{1,64}$/.test(item.conversationId) ||
      !Number.isSafeInteger(item.messageId) || item.messageId<=0 || !['user','assistant'].includes(item.role))
    throw Error('원문 식별자를 확인하세요.');
  const data=await request(base,'/api/conversations/source?'+new URLSearchParams({
    conversationId:item.conversationId,messageId:String(item.messageId),role:item.role}));
  const src=data.source;
  if (!src || src.conversationId!==item.conversationId || src.messageId!==item.messageId || src.role!==item.role ||
      typeof src.content!=='string' || src.content.length>16000 || [...src.content].length>8000 ||
      typeof src.createdAt!=='string' || src.createdAt.length>100 || typeof src.truncated!=='boolean')
    throw Error('원문 응답을 확인할 수 없어요.');
  return src;
}

export async function ownedHistoryList(base) {
  const data=await request(base,'/api/conversations/history');
  if(!Array.isArray(data.conversations)||data.conversations.length>30||
     !data.conversations.every(r=>r&&typeof r.id==='string'&&/^[A-Za-z0-9_-]{1,64}$/.test(r.id)&&
       typeof r.title==='string'&&[...r.title].length<=80&&typeof r.updatedAt==='string'&&r.updatedAt.length<=160)||
     new Set(data.conversations.map(r=>r.id)).size!==data.conversations.length)throw Error('대화 목록 오류');
  return data.conversations;
}
export async function ownedHistoryPage(base,conversationId,before=null) {
  if(typeof conversationId!=='string'||! /^[A-Za-z0-9_-]{1,64}$/.test(conversationId)||
     (before!==null&&(!Number.isSafeInteger(before)||before<=0)))throw Error('대화 식별자 오류');
  const data=await request(base,'/api/conversations/history','POST',{conversationId,before});
  const p=data.history;
  if(!p||p.conversationId!==conversationId||!Array.isArray(p.messages)||p.messages.length>20||
    !p.messages.every((m,i)=>m&&Number.isSafeInteger(m.messageId)&&m.messageId>0&&
       (before===null||m.messageId<before)&&(i===0||p.messages[i-1].messageId<m.messageId)&&
       ['user','assistant'].includes(m.role)&&typeof m.content==='string'&&m.content.length<=2000&&
       [...m.content].length<=1000&&typeof m.createdAt==='string'&&m.createdAt.length<=160&&typeof m.truncated==='boolean')||
    (p.nextBefore!==null&&(!Number.isSafeInteger(p.nextBefore)||p.nextBefore!==p.messages[0]?.messageId||p.messages.length!==20)))
    throw Error('대화 원문 응답 오류');
  return p;
}

export async function documentSearchSources(base) {
  const data=await request(base,'/api/document-search/sources');
  if(!Array.isArray(data.sources)||data.sources.length>50||!data.sources.every(item=>item&&
    typeof item.id==='string'&&/^[a-f0-9]{32}$/.test(item.id)&&typeof item.filename==='string'&&
    item.filename.length>0&&item.filename.length<=400&&Number.isSafeInteger(item.size)&&
    item.size>0&&item.size<=10*1024*1024)||new Set(data.sources.map(item=>item.id)).size!==data.sources.length)
      throw Error('문서 목록 응답 오류');
  return data.sources;
}
export async function searchDocument(base,attachmentId,query) {
  if(typeof attachmentId!=='string'||! /^[a-f0-9]{32}$/.test(attachmentId)||
     typeof query!=='string'||!query.trim()||query.length>4000)throw Error('문서와 검색어를 확인하세요.');
  const data=await request(base,'/api/document-search','POST',{attachmentId,query:query.trim()});
  if(typeof data.matched!=='boolean'||typeof data.truncated!=='boolean'||!Array.isArray(data.snippets)||
     data.snippets.length>3||data.matched!==(data.snippets.length>0)||!data.snippets.every(item=>item&&
       Number.isSafeInteger(item.line)&&item.line>0&&typeof item.text==='string'&&item.text.length<=1000&&
       [...item.text].length<=500&&(item.offset===undefined||Number.isSafeInteger(item.offset)&&item.offset>=0)))
    throw Error('문서 검색 응답 오류');
  const suggestions=data.suggestions??[];
  if(!Array.isArray(suggestions)||suggestions.length>3||
     (data.matched&&suggestions.length)||!suggestions.every(x=>typeof x==='string'&&
      [...x].length>=3&&[...x].length<=33&&/^\p{L}+$/u.test(x)))
    throw Error('문서 검색 제안 응답 오류');
  return {...data,suggestions};
}

export async function previewDocument(base,attachmentId) {
  if(typeof attachmentId!=='string'||! /^[a-f0-9]{32}$/.test(attachmentId))throw Error('문서를 선택하세요.');
  const data=await request(base,'/api/document-search/preview','POST',{attachmentId});
  const src=data.preview;
  if(!src||src.attachmentId!==attachmentId||typeof src.filename!=='string'||!src.filename||
     [...src.filename].length>200||typeof src.text!=='string'||src.text.length>8000||
     [...src.text].length>4000||typeof src.truncated!=='boolean')
    throw Error('원문 미리보기 응답 오류');
  const table=src.table;
  if(table!==undefined&&table!==null&&(!/\.csv$/i.test(src.filename)||
     typeof table.truncated!=='boolean'||!Array.isArray(table.rows)||!table.rows.length||table.rows.length>12||
     !table.rows.every(row=>Array.isArray(row)&&row.length<=16&&row.every(cell=>typeof cell==='string'&&
       cell.length<=320&&[...cell].length<=160))))throw Error('CSV 표 미리보기 응답 오류');
  return src;
}

export async function prepareDocumentUpload(file) {
  const name=file?.name;
  if(typeof name!=='string'||!name||name.length>200||name!==name.trim()||/[/\\\x00-\x1f\x7f]/.test(name)||
     name.includes('..')||! /\.(txt|md|csv|json|log)$/i.test(name)||
     !Number.isSafeInteger(file.size)||file.size<=0||file.size>2*1024*1024||typeof file.arrayBuffer!=='function')
    throw Error('UTF-8 텍스트 파일(최대 2MiB)을 선택하세요.');
  const bytes=new Uint8Array(await file.arrayBuffer());
  if(bytes.length!==file.size)throw Error('파일 크기를 확인할 수 없습니다.');
  const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
  if(!text.trim()||text.includes('\0'))throw Error('비어 있거나 올바른 텍스트가 아닙니다.');
  let binary='';
  for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
  return {filename:name,content_b64:btoa(binary)};
}
export async function storeDocumentUpload(base,prepared,size) {
  const result=await request(base,'/api/document-search/upload','POST',prepared,30000);
  const source=result.source;
  if(!source||typeof source.id!=='string'||! /^[a-f0-9]{32}$/.test(source.id)||
      source.filename!==prepared.filename||source.size!==size)
    throw Error('저장 응답을 확인할 수 없습니다.');
  return source;
}

export function createJob(base, payload) { return request(base, '/api/jobs', 'POST', payload); }
export function addMemory(base, text) { return request(base, '/api/memories', 'POST', {text, source:'user'}); }
export function deleteMemory(base,id) { return request(base, '/api/memories/' + encodeURIComponent(id), 'DELETE'); }

// v0.1.2 persona endpoints. A missing endpoint is shown as unsupported, not simulated.
export function persona(base) { return request(base, '/api/persona'); }
export function savePersona(base, body) { return request(base, '/api/persona', 'PUT', {body}); }
// v0.1.1 upserts memory by body. Approval is an explicit user action.
export async function approveMemory(base, item) {
  const data = await memories(base);
  const current = data.memories.find(m => m.id === item.id && m.body === item.body && m.consent === 0);
  if (!current) throw Error('기억이 변경되었습니다. 새로고침해 주세요.');
  const result = await request(base, '/api/memories', 'POST', {text: current.body, source: 'model', consent: true});
  if (result.memory.id !== item.id || result.memory.consent !== 1) throw Error('승인 상태를 확인하지 못했습니다.');
  return result;
}

// Approval contract: exact server-supplied action hash, no automatic retry.
export function canApproveJob(job) {
  return job?.state === 'pending_approval' && Number.isSafeInteger(job.id) && job.id > 0 &&
    typeof job.actionHash === 'string' && /^[a-f0-9]{64}$/.test(job.actionHash) && typeof job.summary === 'string' && job.summary.trim().length > 0;
}
export async function approveAndRun(base, job) {
  if (!canApproveJob(job)) {
    throw Error('검증된 승인 대상이 아닙니다. 최신 서버 계약이 필요합니다.');
  }
  const root='/api/jobs/'+job.id;
  const expectedActionHash=job.actionHash;
  const result=await request(base,root+'/approve','POST',{expectedActionHash});
  if (result.actionHash !== expectedActionHash || job.actionHash !== expectedActionHash || typeof result.approvalToken !== 'string' || !result.approvalToken || result.approvalToken.length > 2048) {
    throw Error('승인 응답 검증 실패. 실행하지 않았습니다.');
  }
  return request(base,root+'/run','POST',{approvalToken:result.approvalToken,expectedActionHash:result.actionHash},20000);
}
