import {load, save, clear, uid} from './store.js';
import {health, chatComplete, jobs, memories, messages, createJob, addMemory, deleteMemory, resolveBase, setToken, approveMemory, persona, savePersona, canApproveJob, approveAndRun} from './api.js';
import {heroCopy} from './agent.js';
const $ = id => document.getElementById(id);
let settings=load(), connected=false, serverInfo=null, tasks=[], notes=[], chat=[], busy=false, filter='all', epoch=0, pendingJob=null, personaState=null, personaDirty=false, refreshing=0, connecting=false, mutationCount=0;
const labels={pending_approval:'승인 대기',approved:'승인됨',cancelled:'취소',queued:'대기',running:'실행 중',done:'완료',failed:'실패'};
const el=(tag,text,cls)=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e;};
function toast(text){$('toast').textContent=text;$('toast').classList.add('is-on');setTimeout(()=>$('toast').classList.remove('is-on'),2500);}
function show(name){document.querySelectorAll('[data-screen]').forEach(e=>e.classList.toggle('is-active',e.dataset.screen===name));document.querySelectorAll('[data-tab]').forEach(e=>e.classList.toggle('is-active',e.dataset.tab===name));$('main').scrollTop=0;}
function list(id,items,render,empty){const root=$(id);root.replaceChildren();if(!items.length)root.append(el('li',empty,'empty'));else items.forEach(x=>root.append(render(x)));}
function approvalBlocked() {
  return !connected || connecting || busy || mutationCount > 0;
}
function syncApprovalButtons() {
  const blocked = approvalBlocked();
  document.querySelectorAll('[data-approval-eligible]').forEach(button => { button.disabled = blocked; });
}
function changeMutationCount(delta) {
  mutationCount += delta;
  syncApprovalButtons();
}
function taskRow(t){const row=el('li','','row'), body=el('div','','row-main');body.append(el('p',t.title,'row-title'),el('span',labels[t.state]||'알 수 없음','badge badge--'+(t.state==='queued'?'waiting':t.state)));if(t.error)body.append(el('p',t.error,'row-meta'));row.append(body);
if(t.state==='pending_approval'){
  body.append(el('p',t.summary||'작업 세부 내용 미확인','row-meta'));
  const b=el('button','승인하고 실행','btn');b.type='button';
  const eligible = canApproveJob(t);
  if (eligible) b.dataset.approvalEligible = '';
  b.disabled = !eligible || approvalBlocked();
  b.onclick=async()=>{if(b.disabled||approvalBlocked())return;
    if(!confirm('다음 작업을 한 번 실행하도록 승인할까요?\n\n'+t.summary))return;
    changeMutationCount(1);
    const stamp=epoch;
    try {
      await approveAndRun(settings.serverUrl,t);
      if(stamp===epoch)toast('실행 요청 접수 · 서버 상태 확인');
    } catch(e) {
      if(stamp===epoch)toast('승인/실행 상태 재확인 필요: '+e.message);
    } finally {
      try { if(stamp===epoch)await refresh(); }
      finally { changeMutationCount(-1); }
    }
  };row.append(b);
}return row;}
function availableModels(h){const local=h?.providers?.ollama;return local?.reachable===true&&Array.isArray(local.models)?[...new Set(local.models.filter(x=>typeof x==='string'&&x.length>0&&x.length<=120))].slice(0,30):[];}
function syncModels(){const models=availableModels(serverInfo),select=$('localModel');if(models.length&&!models.includes(settings.localModel)){settings.localModel=models[0];save(settings);}select.replaceChildren();if(!models.length){const opt=el('option','서버에서 모델 확인 전');opt.value='';select.append(opt);}else{for(const model of models){const opt=el('option',model);opt.value=model;select.append(opt);}select.value=settings.localModel;}select.disabled=!connected||busy||connecting||!models.length;return models.includes(settings.localModel);}
function render(){const modelReady=syncModels();$('connectShortcut').hidden=connected;const copy=heroCopy(tasks,connected);$('heroTitle').textContent=copy.title;$('heroText').textContent=copy.text;$('statusText').textContent=connected?'서버 연결됨':'연결 안 됨';$('statusDot').dataset.state=connected?'online':'offline';const local=serverInfo&&serverInfo.providers&&serverInfo.providers.ollama;$('brainLine').textContent='두뇌: '+(modelReady?'Ollama · '+settings.localModel:'로컬 모델 연결 미확인');$('chatModeBadge').textContent=modelReady?'로컬 모델':'모델 미확인';$('homeModeHint').textContent=connected?'외부 AI 자동 호출 없음':'서버 미연결 · 가상 응답 없음';$('homeTaskCount').textContent=tasks.filter(t=>t.state==='queued'||t.state==='running'||t.state==='pending_approval').length+'개';$('taskSummary').textContent=tasks.length+'개';list('homeTaskList',tasks.slice(0,3),taskRow,'표시할 작업 없음');list('taskList',tasks.filter(t=>filter==='all'||t.state===filter),taskRow,'표시할 작업 없음');list('memoryList',notes,m=>{const row=el('li','','memory-item');row.append(el('span',m.body+(m.consent===1?'':' · 승인 대기')));const b=el('button','삭제','remove');b.type='button';b.onclick=async()=>{if(!connected||connecting||busy||mutationCount)return;if(!confirm("이 기억을 삭제할까요?"))return;changeMutationCount(1);try{await deleteMemory(settings.serverUrl,m.id);await refresh();}catch(e){toast(e.message);}finally{changeMutationCount(-1);}};row.append(b);if(m.consent===0){const approve=el('button','승인','btn');approve.type='button';approve.onclick=async()=>{if(!connected||connecting||busy||mutationCount||approve.disabled)return;if(!confirm('이 기억을 하루가 대화에서 참고하도록 승인할까요?'))return;approve.disabled=true;changeMutationCount(1);try{await approveMemory(settings.serverUrl,m);await refresh();toast('기억 승인 완료');}catch(e){toast(e.message);}finally{changeMutationCount(-1);approve.disabled=false;}};row.append(approve);}return row;},'표시할 기억 없음');$('messages').replaceChildren();chat.forEach(m=>{const row=el('div','','msg msg--'+m.role);row.append(el('p',m.content,'msg-text'),el('span',m.model||'','msg-meta'));$('messages').append(row);});if(busy)$('messages').append(el('div','로컬 모델 응답 대기 중…','msg msg--assistant msg--thinking'));$('chatSend').disabled=busy||!connected||!modelReady;$('homeQuickForm').querySelector('button').disabled=!connected||!modelReady||busy;$('jobSubmit').disabled=!connected||busy||connecting||mutationCount>0;$('dataSummary').textContent=connected?'서버 데이터 · 대화 '+chat.length+' · 작업 '+tasks.length+' · 기억 '+notes.length:'서버 데이터 미확인';}
function renderPersona(){const active=connected&&personaState!==null;$('personaInput').disabled=!active;$('personaSave').disabled=!active;$('personaStatus').textContent=active?'서버 인격 · 버전 '+personaState.version:'인격 API 미연결 또는 미지원';if(!personaDirty||!active)$('personaInput').value=active?personaState.body:'';}
function disconnected(){connected=false;serverInfo=null;tasks=[];notes=[];chat=[];personaState=null;personaDirty=false;renderPersona();render();}
async function readPersona(stamp,base,seq=refreshing){try{const data=await persona(base);if(stamp!==epoch||seq!==refreshing)return;const p=data.persona||data;if(typeof p.body!=='string'||!Number.isInteger(p.version))throw Error('인격 응답 형식 오류');personaState=p;}catch(e){if(stamp!==epoch||seq!==refreshing)return;personaState=null;personaDirty=false;}renderPersona();}
async function refresh(){const stamp=epoch, seq=++refreshing, base=settings.serverUrl,id=settings.conversationId;try{const [h,j,m,c]=await Promise.all([health(base),jobs(base),memories(base),messages(base,id)]);if(stamp!==epoch||seq!==refreshing)return false;if(h.policy?.externalAllowed!==false)throw Error("외부 API가 활성화된 서버입니다.");serverInfo=h;tasks=j.jobs;notes=m.memories;chat=c.messages;connected=true;render();await readPersona(stamp,base,seq);return stamp===epoch;}catch(e){if(stamp===epoch&&seq===refreshing){disconnected();$('testResult').textContent=e.message;}return false;}}
async function connect(){if(busy||connecting||mutationCount)return;connecting=true;syncApprovalButtons();const btn=$('testServer');btn.disabled=true;try{const raw=$('serverUrl').value.trim(),url=resolveBase(raw);const candidateToken=$('serverToken').value.trim();$('testResult').textContent='연결 확인 중…';const h=await health(url,candidateToken);if(h.policy?.externalAllowed!==false)throw Error('외부 API가 허용된 서버에는 연결하지 않습니다.');epoch++;pendingJob=null;disconnected();if(settings.serverUrl!==url)settings.conversationId=uid();settings.serverUrl=url;const models=availableModels(h);settings.localModel=models.includes(settings.localModel)?settings.localModel:(models[0]||'');setToken(candidateToken);save(settings);if(await refresh())$('testResult').textContent='서버 연결 확인';}catch(e){$('testResult').textContent=e.message;}finally{connecting=false;syncApprovalButtons();btn.disabled=false;render();}}
async function send(text){if(!text.trim()||busy||connecting||mutationCount||!connected||!availableModels(serverInfo).includes(settings.localModel))return;busy=true;render();try{const data=await chatComplete({...settings,message:text.trim()});settings.conversationId=data.conversationId;save(settings);await refresh();}catch(e){toast('응답 실패: '+e.message);await refresh();}finally{busy=false;render();}}
$('personaInput').oninput=()=>{personaDirty=true;};
$('personaForm').onsubmit=async e=>{e.preventDefault();if(!connected||connecting||busy||mutationCount||!personaState||$('personaSave').disabled)return;const body=$('personaInput').value.trim();if(!body){toast('인격을 입력하세요.');return;}const stamp=epoch;$('personaSave').disabled=true;changeMutationCount(1);try{await savePersona(settings.serverUrl,body);if(stamp!==epoch)return;personaDirty=false;await readPersona(stamp,settings.serverUrl);toast(personaState?'인격 저장 완료':'인격 저장 결과 재확인 필요');}catch(err){toast(err.message);}finally{changeMutationCount(-1);renderPersona();}};
$('serverUrl').value=settings.serverUrl;$('localModel').onchange=()=>{const model=$('localModel').value;if(!busy&&!connecting&&connected&&availableModels(serverInfo).includes(model)){settings.localModel=model;save(settings);render();}};
document.querySelectorAll('[data-tab]').forEach(t=>t.onclick=()=>show(t.dataset.tab));
$('statusBtn').onclick=()=>connected?refresh():show('settings');$('connectShortcut').onclick=()=>show('settings');$('testServer').onclick=connect;
$('homeQuickForm').onsubmit=e=>{e.preventDefault();if(!connected){toast('먼저 서버를 연결하세요.');return;}const x=$('homeQuickInput');show('chat');send(x.value);x.value='';};
$('chatForm').onsubmit=e=>{e.preventDefault();if(!connected||busy)return;const x=$('chatInput');if(!availableModels(serverInfo).includes(settings.localModel))return;send(x.value);x.value='';};
$('taskFilters').onclick=e=>{const b=e.target.closest('[data-filter]');if(!b)return;filter=b.dataset.filter;document.querySelectorAll('[data-filter]').forEach(x=>x.classList.toggle('is-active',x===b));render();};
$('jobForm').onsubmit=async e=>{e.preventDefault();if(!connected||connecting||busy||mutationCount)return;const input=$('jobInput'),message=input.value.trim();if(!message)return;const button=$('jobSubmit');if(button.disabled)return;button.disabled=true;changeMutationCount(1);try{if(!pendingJob||pendingJob.message!==message)pendingJob={requestId:crypto.randomUUID(),conversationId:settings.conversationId,message};await createJob(settings.serverUrl,pendingJob);pendingJob=null;input.value='';await refresh();toast('서버에 작업 등록 · 실행 워커 별도 필요');}catch(err){toast(err.message);}finally{changeMutationCount(-1);button.disabled=false;}};
$('memoryForm').onsubmit=async e=>{e.preventDefault();if(!connected||connecting||busy||mutationCount)return;const input=$('memoryInput');if(!input.value.trim())return;changeMutationCount(1);try{await addMemory(settings.serverUrl,input.value.trim());input.value='';await refresh();}catch(err){toast(err.message);}finally{changeMutationCount(-1);}};
$('resetData').onclick=()=>{if(busy||connecting||mutationCount||!confirm('연결 설정만 초기화합니다. 서버 데이터는 삭제하지 않습니다.'))return;epoch++;clear();setToken('');settings=load();$('serverToken').value='';$('serverUrl').value='';$('localModel').value=settings.localModel;pendingJob=null;disconnected();};
setInterval(()=>{if(connected&&!busy&&!connecting&&!mutationCount&&document.visibilityState==='visible')refresh();},10000);renderPersona();render();
