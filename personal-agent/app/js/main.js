import {load, save, clear, uid} from './store.js';
import {health, chatComplete, jobs, listGoals, saveGoal, finishGoalStep, memories, messages, createJob, addMemory, deleteMemory, resolveBase, setToken, approveMemory, persona, savePersona, canApproveJob, approveAndRun, searchConversationSources, readConversationSource, ownedHistoryList, ownedHistoryPage, documentSearchSources, searchDocument, previewDocument, prepareDocumentUpload, storeDocumentUpload, localDeviceStatus} from './api.js';
import {heroCopy} from './agent.js';
import {localDeadlineToIso, selectNextAction} from './next-action.mjs';
import {createConversationSearch} from './conversation-search.mjs';
import {createDocumentSearch} from './document-search.mjs';
import {createConversationHistory} from './conversation-history.mjs';
const $ = id => document.getElementById(id);
let settings=load(), connected=false, serverInfo=null, tasks=[], notes=[], chat=[], busy=false, filter='all', epoch=0, pendingJob=null, personaState=null, personaDirty=false, refreshing=0, connecting=false, mutationCount=0;
const labels={pending_approval:'승인 대기',approved:'승인됨',cancelled:'취소',queued:'대기',running:'실행 중',done:'완료',failed:'실패'};
const el=(tag,text,cls)=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e;};
function toast(text){$('toast').textContent=text;$('toast').classList.add('is-on');setTimeout(()=>$('toast').classList.remove('is-on'),2500);}
function show(name){document.querySelectorAll('[data-screen]').forEach(e=>e.classList.toggle('is-active',e.dataset.screen===name));document.querySelectorAll('[data-tab]').forEach(e=>e.classList.toggle('is-active',e.dataset.tab===name));$('main').scrollTop=0;}
function list(id,items,render,empty){const root=$(id);root.replaceChildren();if(!items.length)root.append(el('li',empty,'empty'));else items.forEach(x=>root.append(render(x)));}
let deviceGeneration=0,deviceBusy=false;
function deviceReset(message='조회 전'){
  deviceGeneration++;deviceBusy=false;
  for(const id of ['localDevicePairing','localDeviceMonitor','localDeviceAccessibility','localDeviceScreen'])
    $(id).textContent='미확인';
  $('localDeviceStatus').textContent=message;
  $('localDeviceAuthority').textContent='실행 권한 없음 · 상태 조회 전용';
  $('localDeviceRefresh').disabled=false;
}
$('localDeviceRefresh').onclick=async()=>{
  if(deviceBusy)return;
  deviceReset();
  if(!connected||connecting){$('localDeviceStatus').textContent='인증된 로컬 서버를 먼저 연결하세요.';return;}
  const generation=deviceGeneration,stamp=epoch,base=settings.serverUrl;
  const current=()=>generation===deviceGeneration&&stamp===epoch&&base===settings.serverUrl&&connected&&!connecting;
  deviceBusy=true;$('localDeviceRefresh').disabled=true;$('localDeviceStatus').textContent='조회 중…';
  try{
    const result=await localDeviceStatus(base);
    if(!current())return;
    const permissions=value=>value===null?'미확인':value?'허용':'미허용';
    $('localDevicePairing').textContent={bound:'연결됨',unavailable:'미확인',not_configured:'설정되지 않음'}[result.pairing];
    $('localDeviceMonitor').textContent={fresh:'조회 시 정상',unavailable:'미확인',stale:'오래됨 · 재확인 필요',stopped:'중지됨'}[result.monitor];
    $('localDeviceAccessibility').textContent=permissions(result.accessibility);
    $('localDeviceScreen').textContent=permissions(result.screenRecording);
    $('localDeviceStatus').textContent='조회 당시 상태 · '+new Date().toLocaleTimeString('ko-KR');
  }catch{
    if(current())$('localDeviceStatus').textContent='기기 상태를 확인할 수 없어요. 인증된 이 맥의 로컬 화면에서 다시 조회하세요.';
  }finally{
    if(current()){deviceBusy=false;$('localDeviceRefresh').disabled=false;}
  }
};
let goalRows=[],goalBusy=false,goalGeneration=0,pendingGoal=null;
function goalConnection(){return {epoch,base:settings.serverUrl};}
function goalCurrent(stamp){return connected&&!connecting&&stamp.epoch===epoch&&stamp.base===settings.serverUrl;}
function goalReset(){goalGeneration++;goalRows=[];pendingGoal=null;goalBusy=false;$('goalTitle').value='';$('goalSteps').value='';$('goalEvidence').value='';$('goalStatus').textContent='';goalRender('');}
function goalRender(id){
  const select=$('goalSelect'), placeholder=el('option','목표 선택');placeholder.value='';select.replaceChildren(placeholder);
  for(const goal of goalRows){const option=el('option',goal.title);option.value=goal.id;select.append(option);}
  select.value=goalRows.some(g=>g.id===id)?id:'';
  const goal=goalRows.find(g=>g.id===select.value),root=$('goalMilestones');root.replaceChildren();
  $('goalEvidence').value='';$('goalFinishForm').hidden=!goal||goal.nextStep===null;
  $('goalNext').textContent=!goal?'':goal.nextStep===null?'모든 단계 완료 기록됨':'다음 단계: '+goal.steps[goal.nextStep].title;
  if(goal)for(const step of goal.steps){const item=el('li',(step.evidence===null?'대기 · ':'기록 완료 · ')+step.title,'row');if(step.evidence!==null)item.append(el('p','완료 근거: '+step.evidence,'row-meta'));root.append(item);}
}
function goalUpsert(goal){goalRows=[goal,...goalRows.filter(g=>g.id!==goal.id)].slice(0,50);goalRender(goal.id);}
async function goalAction(work){
  if(!connected||connecting||goalBusy||busy||mutationCount)return;
  goalBusy=true;const stamp=goalConnection(),generation=goalGeneration,current=()=>goalCurrent(stamp)&&generation===goalGeneration;
  changeMutationCount(1);
  try{await work(stamp.base,current);}catch(e){if(current())$('goalStatus').textContent=e.message;}finally{if(current())goalBusy=false;changeMutationCount(-1);}
}
$('goalLoad').onclick=()=>goalAction(async(base,current)=>{const rows=await listGoals(base);if(!current())return;const id=$('goalSelect').value;goalRows=rows;goalRender(id);$('goalStatus').textContent='목표 '+rows.length+'개';});
$('goalSelect').onchange=()=>{if(!goalBusy)goalRender($('goalSelect').value);};
$('goalCreateForm').onsubmit=e=>{e.preventDefault();return goalAction(async(base,current)=>{
  const title=$('goalTitle').value.trim(),steps=$('goalSteps').value.split(/\r?\n/).map(t=>t.trim()).filter(Boolean);
  if(!title||[...title].length>160||!steps.length||steps.length>12||steps.some(t=>[...t].length>200)||new Set(steps).size!==steps.length)throw Error('목표와 중복 없는 단계 1~12개를 확인하세요.');
  const key=JSON.stringify([title,steps]);if(!pendingGoal||pendingGoal.key!==key)pendingGoal={key,payload:{requestId:crypto.randomUUID().replace(/-/g,''),title,steps}};
  const goal=await saveGoal(base,pendingGoal.payload);if(!current())return;pendingGoal=null;
  if($('goalTitle').value.trim()===title&&JSON.stringify($('goalSteps').value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean))===JSON.stringify(steps)){$('goalTitle').value='';$('goalSteps').value='';}
  goalUpsert(goal);$('goalStatus').textContent='목표 등록 확인 · 자동 실행 아님';
});};
$('goalFinishForm').onsubmit=e=>{e.preventDefault();return goalAction(async(base,current)=>{
  const selected=goalRows.find(g=>g.id===$('goalSelect').value),evidence=$('goalEvidence').value.trim();
  if(!selected||selected.nextStep===null||!evidence||[...evidence].length>500)throw Error('현재 단계의 완료 근거를 입력하세요.');
  const goal=await finishGoalStep(base,{goalId:selected.id,revision:selected.revision,step:selected.nextStep,evidence});
  if(!current())return;goalUpsert(goal);$('goalStatus').textContent='사용자 완료 기록 저장 · 독립 검증 아님';
});};
const historyView=createConversationHistory({
  getConnection:()=>({connected:connected&&!connecting,epoch,base:settings.serverUrl}),
  list:ownedHistoryList,page:ownedHistoryPage,
  showList:items=>{const placeholder=el('option','대화 선택');placeholder.value='';$('historyRoom').replaceChildren(placeholder);
    for(const item of items){const option=el('option',item.title);option.value=item.id;$('historyRoom').append(option);}},
  showPage:(items,older)=>{const root=$('historyMessages');root.replaceChildren();
    for(const item of items){const row=el('li','','row'),body=el('div','','row-main');
      body.append(el('p',item.content,'source-detail-text'),
        el('p',(item.role==='user'?'내 발언':'하루 답변')+' · '+item.createdAt+(item.truncated?' · 앞 1,000자':''),
          'row-meta'));row.append(body);root.append(row);}
    $('historyOlder').hidden=!older;},
  showStatus:text=>{$('historyStatus').textContent=text;}
});
$('historyLoad').onclick=()=>historyView.load();
$('historyRoom').onchange=()=>historyView.clearPage();
$('historyOpen').onclick=()=>historyView.open($('historyRoom').value);
$('historyOlder').onclick=()=>historyView.open($('historyRoom').value,true);
const sourceSearch=createConversationSearch({
  getConnection:()=>({connected:connected&&!connecting,epoch,base:settings.serverUrl}),
  search:searchConversationSources,
  readSource:readConversationSource,
  showDetail:detail=>{
    $('sourceDetail').hidden=!detail;
    $('sourceDetailMeta').textContent=!detail?'':detail.loading?'원문 확인 중…':detail.error?'원문을 조회할 수 없어요.':
      (detail.role==='user'?'내 발언':'하루 답변')+' · '+detail.createdAt+(detail.truncated?' · 앞부분만 표시':' · 저장된 원문');
    $('sourceDetailText').textContent=detail?.content||'';
  },
  showStatus:text=>{$('sourceSearchStatus').textContent=text;},
  showResults:rows=>{
    const root=$('sourceSearchResults'); root.replaceChildren();
    for(const item of rows){
      const row=el('li','','row'),body=el('div','','row-main');
      body.append(el('p',item.snippet,'row-title'),
                  el('p',item.conversationTitle+' · '+(item.role==='user'?'내 발언':'하루 답변')+' · '+item.createdAt,'row-meta'));
      const button=el('button','원문 보기','btn');button.type='button';
      button.onclick=()=>{const pending=sourceSearch.open(item); if(!$('sourceDetail').hidden)$('sourceDetailClose').focus();return pending;};
      row.append(body,button);root.append(row);
    }
  }
});
$('sourceSearchForm').onsubmit=e=>{e.preventDefault();return sourceSearch.run($('sourceSearchInput').value,$('sourceSearchRole').value);};
$('sourceSearchRole').onchange=()=>sourceSearch.reset();
$('sourceSearchInput').oninput=()=>sourceSearch.reset();
$('sourceDetailClose').onclick=()=>sourceSearch.closeDetail();
const docSearch=createDocumentSearch({
  getConnection:()=>({connected:connected&&!connecting,epoch,base:settings.serverUrl}),
  sources:documentSearchSources, search:searchDocument, preview:previewDocument,
  showPreview:source=>{
    $('docSearchPreviewPanel').hidden=!source;
    $('docSearchPreviewName').textContent=source?.filename||'';
    $('docSearchPreviewText').textContent=source?.text||'';
    const box=$('docSearchPreviewTable');box.replaceChildren();box.hidden=!source?.table;
    $('docSearchPreviewTableStatus').textContent=source?.table?
      (source.table.truncated?'CSV 표 일부 · 최대 12행, 16열, 셀 160자':'CSV 표 · 원문 값'):
      (source&&/\.csv$/i.test(source.filename)?'표 미리보기 제한 · 아래 원문 확인':'');
    if(source?.table){
      const table=el('table'),body=el('tbody');table.style.borderCollapse='collapse';
      for(const values of source.table.rows){
        const row=el('tr');
        for(const val of values){const cell=el('td',val);cell.style.cssText='padding:6px;border:1px solid currentColor;white-space:pre-wrap;min-width:5rem;overflow-wrap:anywhere';row.append(cell);}
        body.append(row);
      }
      table.append(body);box.append(table);
    }
  },
  showStatus:text=>{$('docSearchStatus').textContent=text;},
  showSources:items=>{
    const select=$('docSearchFile'), placeholder=el('option','문서 선택');placeholder.value='';
    select.replaceChildren(placeholder);
    for(const item of items){const option=el('option',item.filename+' · '+item.size+' B');option.value=item.id;select.append(option);}
  },
  showResults:items=>{
    const root=$('docSearchResults');root.replaceChildren();
    for(const item of items){const row=el('li','','row'),body=el('div','','row-main');
      body.append(el('p',item.text,'row-title'),el('p',item.line+'행'+(item.offset===undefined?'':' · '+(item.offset+1)+'자부터'),'row-meta'));
      row.append(body);root.append(row);}
  }
});
$('docSearchLoad').onclick=()=>docSearch.load();
$('docSearchPreview').onclick=()=>docSearch.openPreview($('docSearchFile').value);
$('docSearchPreviewClose').onclick=()=>docSearch.clearResults();
$('docSearchFile').onchange=()=>docSearch.clearResults();
$('docSearchInput').oninput=()=>docSearch.clearResults();
$('docSearchForm').onsubmit=e=>{e.preventDefault();return docSearch.run($('docSearchFile').value,$('docSearchInput').value);};
$('docSearchUploadForm').onsubmit=async e=>{
  e.preventDefault();
  const input=$('docSearchUploadFile'),button=$('docSearchUpload'),status=$('docUploadStatus');
  if(!connected||connecting||busy||mutationCount||button.disabled)return;
  const file=input.files?.[0];if(!file)return;
  if(!confirm('선택한 파일을 현재 연결된 개인 서버에 저장할까요? 원본이 서버에 보관됩니다.'))return;
  const stamp=epoch,base=settings.serverUrl;
  const current=()=>connected&&!connecting&&stamp===epoch&&base===settings.serverUrl;
  changeMutationCount(1);button.disabled=true;status.textContent='파일 확인 중…';
  let submitted=false;
  try{
    const prepared=await prepareDocumentUpload(file);
    if(!current())return;
    status.textContent='서버에 저장 중…';submitted=true;
    const source=await storeDocumentUpload(base,prepared,file.size);
    if(!current())return;
    status.textContent='저장 확인: '+source.filename;
    if(input.files?.[0]===file)input.value='';
    await docSearch.load();
    if(current()&&Array.from($('docSearchFile').children).some(option=>option.value===source.id))
      $('docSearchFile').value=source.id;
  }catch{
    if(current())status.textContent=submitted?'저장 상태를 확인하지 못했어요. 다시 저장하기 전에 문서 목록을 확인하세요.':'지원되는 UTF-8 텍스트 파일을 선택하세요.';
  }finally{button.disabled=false;changeMutationCount(-1);}
};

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
function taskRow(t){const row=el('li','','row'), body=el('div','','row-main');body.append(el('p',t.title,'row-title'),el('span',labels[t.state]||'알 수 없음','badge badge--'+(t.state==='queued'?'waiting':t.state)));if(t.error)body.append(el('p',t.error,'row-meta'));row.append(body);row.dataset.jobId=String(t.id);row.tabIndex=-1;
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
function renderNextAction() {
  const action = connected ? selectNextAction(tasks, Date.now(), canApproveJob) : null;
  $('nextActionCard').hidden = !action;
  if (!action) {
    $('nextActionTitle').textContent = '';
    $('nextActionReason').textContent = '';
    $('nextActionOpen').onclick = null;
    return;
  }
  $('nextActionTitle').textContent = action.title;
  const fmt = new Intl.DateTimeFormat('ko-KR', {dateStyle:'medium', timeStyle:'short'});
  const date = action.due === null ? null : fmt.format(action.due);
  $('nextActionReason').textContent = action.reason === 'overdue' ? '최근 목록 · 마감 지남 · ' + date :
    action.reason === 'earliest_deadline' ? '최근 목록에서 가장 가까운 마감 · ' + date : '최근 목록 · 마감일 미정, 오래 기다린 작업부터';
  $('nextActionOpen').onclick = () => {
    show('tasks');
    $('taskFilters').querySelector('[data-filter="all"]').click();
    const row = Array.from($('taskList').children).find(el => el.dataset.jobId === String(action.id));
    if (row) row.focus();
  };
}
function render(){renderNextAction();const copy=heroCopy(tasks,connected);$('heroTitle').textContent=copy.title;$('heroText').textContent=copy.text;$('statusText').textContent=connected?'서버 연결됨':'연결 안 됨';$('statusDot').dataset.state=connected?'online':'offline';const local=serverInfo&&serverInfo.providers&&serverInfo.providers.ollama;$('brainLine').textContent='두뇌: '+(local&&local.reachable?'Ollama · '+settings.localModel+' (설정)':'로컬 모델 연결 미확인');$('chatModeBadge').textContent=local&&local.reachable?'로컬 모델':'모델 미확인';$('homeModeHint').textContent=connected?'외부 AI 자동 호출 없음':'서버 미연결 · 가상 응답 없음';$('homeTaskCount').textContent=tasks.filter(t=>t.state==='queued'||t.state==='running'||t.state==='pending_approval').length+'개';$('taskSummary').textContent=tasks.length+'개';list('homeTaskList',tasks.slice(0,3),taskRow,'표시할 작업 없음');list('taskList',tasks.filter(t=>filter==='all'||t.state===filter),taskRow,'표시할 작업 없음');list('memoryList',notes,m=>{const row=el('li','','memory-item');row.append(el('span',m.body+(m.consent===1?'':' · 승인 대기')));const b=el('button','삭제','remove');b.type='button';b.onclick=async()=>{if(!connected||connecting||busy||mutationCount)return;if(!confirm("이 기억을 삭제할까요?"))return;changeMutationCount(1);try{await deleteMemory(settings.serverUrl,m.id);await refresh();}catch(e){toast(e.message);}finally{changeMutationCount(-1);}};row.append(b);if(m.consent===0){const approve=el('button','승인','btn');approve.type='button';approve.onclick=async()=>{if(!connected||connecting||busy||mutationCount||approve.disabled)return;if(!confirm('이 기억을 하루가 대화에서 참고하도록 승인할까요?'))return;approve.disabled=true;changeMutationCount(1);try{await approveMemory(settings.serverUrl,m);await refresh();toast('기억 승인 완료');}catch(e){toast(e.message);}finally{changeMutationCount(-1);approve.disabled=false;}};row.append(approve);}return row;},'표시할 기억 없음');$('messages').replaceChildren();chat.forEach(m=>{const row=el('div','','msg msg--'+m.role);row.append(el('p',m.content,'msg-text'),el('span',m.model||'','msg-meta'));$('messages').append(row);});if(busy)$('messages').append(el('div','로컬 모델 응답 대기 중…','msg msg--assistant msg--thinking'));$('chatSend').disabled=busy||!connected;$('dataSummary').textContent=connected?'서버 데이터 · 대화 '+chat.length+' · 작업 '+tasks.length+' · 기억 '+notes.length:'서버 데이터 미확인';}
function renderPersona(){const active=connected&&personaState!==null;$('personaInput').disabled=!active;$('personaSave').disabled=!active;$('personaStatus').textContent=active?'서버 인격 · 버전 '+personaState.version:'인격 API 미연결 또는 미지원';if(!personaDirty||!active)$('personaInput').value=active?personaState.body:'';}
function disconnected(){deviceReset();goalReset();historyView.reset();docSearch.reset();$('docSearchUploadFile').value='';$('docUploadStatus').textContent='';$('docSearchInput').value='';sourceSearch.reset();$('sourceSearchInput').value='';connected=false;serverInfo=null;tasks=[];notes=[];chat=[];personaState=null;personaDirty=false;renderPersona();render();}
async function readPersona(stamp,base,seq=refreshing){try{const data=await persona(base);if(stamp!==epoch||seq!==refreshing)return;const p=data.persona||data;if(typeof p.body!=='string'||!Number.isInteger(p.version))throw Error('인격 응답 형식 오류');personaState=p;}catch(e){if(stamp!==epoch||seq!==refreshing)return;personaState=null;personaDirty=false;}renderPersona();}
async function refresh(){const stamp=epoch, seq=++refreshing, base=settings.serverUrl,id=settings.conversationId;try{const [h,j,m,c]=await Promise.all([health(base),jobs(base),memories(base),messages(base,id)]);if(stamp!==epoch||seq!==refreshing)return false;if(h.policy?.externalAllowed!==false)throw Error("외부 API가 활성화된 서버입니다.");serverInfo=h;tasks=j.jobs;notes=m.memories;chat=c.messages;connected=true;render();await readPersona(stamp,base,seq);return stamp===epoch;}catch(e){if(stamp===epoch&&seq===refreshing){disconnected();$('testResult').textContent=e.message;}return false;}}
async function connect(){if(busy||connecting||mutationCount)return;connecting=true;deviceReset();syncApprovalButtons();const btn=$('testServer');btn.disabled=true;try{const raw=$('serverUrl').value.trim(),url=resolveBase(raw);const model=$('localModel').value.trim(),candidateToken=$('serverToken').value.trim();if(!model)throw Error('로컬 모델명을 입력하세요.');$('testResult').textContent='연결 확인 중…';const h=await health(url,candidateToken);if(h.policy?.externalAllowed!==false)throw Error('외부 API가 허용된 서버에는 연결하지 않습니다.');epoch++;pendingJob=null;disconnected();if(settings.serverUrl!==url)settings.conversationId=uid();settings.serverUrl=url;settings.localModel=model;setToken(candidateToken);save(settings);if(await refresh())$('testResult').textContent='서버 연결 확인';}catch(e){$('testResult').textContent=e.message;}finally{connecting=false;syncApprovalButtons();btn.disabled=false;}}
async function send(text){if(!text.trim()||busy||connecting||mutationCount||!connected)return false;busy=true;render();try{const data=await chatComplete({...settings,message:text.trim()});settings.conversationId=data.conversationId;save(settings);await refresh();return true;}catch(e){toast('응답 실패: '+e.message);await refresh();return false;}finally{busy=false;render();}}
async function submitChat(input,source){const draft=input.value;if(await send(draft)){if(input.value===draft)input.value='';if(source==='home')show('chat');}}
$('personaInput').oninput=()=>{personaDirty=true;};
$('personaForm').onsubmit=async e=>{e.preventDefault();if(!connected||connecting||busy||mutationCount||!personaState||$('personaSave').disabled)return;const body=$('personaInput').value.trim();if(!body){toast('인격을 입력하세요.');return;}const stamp=epoch;$('personaSave').disabled=true;changeMutationCount(1);try{await savePersona(settings.serverUrl,body);if(stamp!==epoch)return;personaDirty=false;await readPersona(stamp,settings.serverUrl);toast(personaState?'인격 저장 완료':'인격 저장 결과 재확인 필요');}catch(err){toast(err.message);}finally{changeMutationCount(-1);renderPersona();}};
$('serverUrl').value=settings.serverUrl;$('localModel').value=settings.localModel;
document.querySelectorAll('[data-tab]').forEach(t=>t.onclick=()=>show(t.dataset.tab));
$('statusBtn').onclick=()=>refresh();$('testServer').onclick=connect;
$('homeQuickForm').onsubmit=e=>{e.preventDefault();if(!connected){toast('먼저 서버를 연결하세요.');return;}return submitChat($('homeQuickInput'),'home');};
$('chatForm').onsubmit=e=>{e.preventDefault();return submitChat($('chatInput'),'chat');};
$('taskFilters').onclick=e=>{const b=e.target.closest('[data-filter]');if(!b)return;filter=b.dataset.filter;document.querySelectorAll('[data-filter]').forEach(x=>x.classList.toggle('is-active',x===b));render();};
$('jobForm').onsubmit=async e=>{e.preventDefault();if(!connected||connecting||busy||mutationCount)return;const input=$('jobInput'),deadlineInput=$('jobDeadline'),message=input.value.trim();if(!message)return;const dueAt=deadlineInput.value?localDeadlineToIso(deadlineInput.value):null;if(deadlineInput.value&&!dueAt){toast('유효한 마감일을 입력해 주세요.');return;}const button=$('jobSubmit');if(button.disabled)return;button.disabled=true;changeMutationCount(1);try{if(!pendingJob||pendingJob.message!==message||pendingJob.conversationId!==settings.conversationId||(pendingJob.payload?.dueAt??null)!==dueAt){pendingJob={requestId:crypto.randomUUID(),conversationId:settings.conversationId,message};if(dueAt)pendingJob.payload={dueAt};}await createJob(settings.serverUrl,pendingJob);pendingJob=null;input.value='';deadlineInput.value='';await refresh();toast('서버에 작업 등록 · 실행 워커 별도 필요');}catch(err){toast(err.message);}finally{changeMutationCount(-1);button.disabled=false;}};
$('memoryForm').onsubmit=async e=>{e.preventDefault();if(!connected||connecting||busy||mutationCount)return;const input=$('memoryInput');if(!input.value.trim())return;changeMutationCount(1);try{await addMemory(settings.serverUrl,input.value.trim());input.value='';await refresh();}catch(err){toast(err.message);}finally{changeMutationCount(-1);}};
$('resetData').onclick=()=>{if(busy||connecting||mutationCount||!confirm('연결 설정만 초기화합니다. 서버 데이터는 삭제하지 않습니다.'))return;epoch++;clear();setToken('');settings=load();$('serverToken').value='';$('serverUrl').value='';$('localModel').value=settings.localModel;pendingJob=null;disconnected();};
setInterval(()=>{if(connected&&!busy&&!connecting&&!mutationCount&&document.visibilityState==='visible')refresh();},10000);renderPersona();render();
