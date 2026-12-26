import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {webcrypto} from 'node:crypto';
if(!globalThis.crypto)globalThis.crypto=webcrypto;
globalThis.location={origin:'http://localhost'}; globalThis.localStorage={getItem:()=>null,setItem:()=>{}};
globalThis.setInterval=()=>0;
const elements=new Map();
function el(){return {value:'',textContent:'',children:[],dataset:{},style:{},classList:{add(){},remove(){},toggle(){}},
 replaceChildren(...nodes){this.children=nodes;},append(...nodes){this.children.push(...nodes);},focus(){}};}
const tabs=[el(),el()];tabs[0].dataset.screen='home';tabs[1].dataset.screen='chat';let shown='';
tabs.forEach(t=>t.classList.toggle=(_,active)=>{if(active)shown=t.dataset.screen});
globalThis.document={getElementById(id){if(!elements.has(id))elements.set(id,el());return elements.get(id);},querySelectorAll(sel){return sel==='[data-screen]'?tabs:[]},createElement:el};
let code=200, hold=false, resolve;const posts=[];
let uploadCount=0,csvPreview=false,goalFixture=null,deviceCalls=0,deviceHold=false,deviceResolve,devicePayload={ok:true,pairing:'bound',monitor:'fresh',accessibility:true,screenRecording:false,focus:'permission_ready',remoteActionsEnabled:false,executionAuthorized:false};globalThis.confirm=()=>false;
globalThis.fetch=async (url,opts)=>{
 const p=new URL(url).pathname;
 const out=(json,status=200)=>new Response(JSON.stringify(json),{status});
 switch(p){
 case '/api/health':return out({ok:true,policy:{externalAllowed:false}});
 case '/api/local-device/status':
  deviceCalls++; assert.equal(opts.method,'GET');assert.equal(opts.body,undefined);assert.equal(opts.cache,'no-store');assert.equal(opts.headers['X-Haru-Token'],'fixture-token');
  if(deviceHold)await new Promise(r=>{deviceResolve=r});
  return out(devicePayload);
 case '/api/goals':
  if(opts.method==='GET')return out({ok:true,goals:goalFixture?[goalFixture]:[]});
  {const body=JSON.parse(opts.body);goalFixture={id:body.requestId,title:body.title,steps:body.steps.map(title=>({title,evidence:null})),revision:0,createdAt:'t1',nextStep:0,state:'in_progress',executionAuthorized:false,independentlyVerified:false};return out({ok:true,goal:goalFixture},201);}
 case '/api/goals/complete-step':
  {const body=JSON.parse(opts.body);assert.equal(body.revision,goalFixture.revision);assert.equal(body.step,goalFixture.nextStep);goalFixture.steps[body.step].evidence=body.evidence;goalFixture.revision++;goalFixture.nextStep=1;return out({ok:true,goal:goalFixture});}
 case '/api/jobs':return out({ok:true,jobs:[]});
 case '/api/memories':return out({ok:true,memories:[]});
 case '/api/conversations/history':
  return opts.method==='GET'?out({ok:true,conversations:[{id:'fixture',title:'saved',updatedAt:'t1'}]}):out({ok:true,history:{conversationId:'fixture',messages:[{messageId:1,role:'user',content:'<img>saved history',createdAt:'t1',truncated:false}],nextBefore:null}});
 case '/api/conversations/search':return out({ok:true,roleFilter:'user',count:1,results:[{
   conversationId:'fixture',messageId:1,role:'user',conversationTitle:'fixture',snippet:'sample',createdAt:'t1'}]});
 case '/api/conversations/source':return out({ok:true,source:{conversationId:'fixture',messageId:1,
   role:'user',content:'<script>literal test</script>',createdAt:'t1',truncated:false}});
 case '/api/document-search/sources':return out({ok:true,sources:[{id:'a'.repeat(32),filename:'test.txt',size:10}]});
 case '/api/document-search/preview':if(csvPreview)return out({ok:true,preview:{attachmentId:'a'.repeat(32),filename:'test.csv',text:'raw',truncated:false,table:{rows:[['<img>','=SUM(1,2)']],truncated:true}}});return out({ok:true,preview:{attachmentId:'a'.repeat(32),filename:'test.txt',text:'<script>literal preview</script>',truncated:false}});
 case '/api/document-search/upload':
   uploadCount++;return out({ok:true,source:{id:'a'.repeat(32),filename:'test.txt',size:10}},201);
 case '/api/document-search':return out({ok:true,matched:true,truncated:false,snippets:[{line:1,text:'<img>literal document'}]});
 case '/api/persona':return out({ok:true,body:'',version:1});
 case '/api/chat':
   posts.push(JSON.parse(opts.body).message);
   if(hold)await new Promise(r=>{resolve=r});
   return code===200 ? out({ok:true,conversationId:'conv_result'}) : out({ok:false,error:'synthetic upstream error'},500);
 default:return out({ok:true,messages:[]});
 }
};
const dir=new URL('../app/js/',import.meta.url);
const read=(file)=>readFileSync(new URL(file,dir),'utf8');
const asModule=(source)=>'data:text/javascript;base64,'+Buffer.from(source).toString('base64');
const app=read('main.js').replace(/'\.\/((?:store|api|agent)\.js|(?:next-action|conversation-search|document-search|conversation-history)\.mjs)'/g,(_,file)=>JSON.stringify(new URL(file,dir).href));
await import(asModule(app));
const E=(id)=>document.getElementById(id);
const submit=(id)=>E(id).onsubmit({preventDefault(){}});
await E('testServer').onclick();
const results=[];
async function check(name,fn){try{await fn(); results.push([name,true]);}catch(e){results.push([name,false,e.message]);}}
await check('HTTP 500 retains chat input',async()=>{
 code=500; E('chatInput').value='가상 입력'; await submit('chatForm');await new Promise(r=>setTimeout(r,20));
 assert.equal(E('chatInput').value,'가상 입력');
});
await check('HTTP 500 retains quick input without navigation',async()=>{
 code=500; E('homeQuickInput').value='빠른 입력';await submit('homeQuickForm');await new Promise(r=>setTimeout(r,20));
 assert.equal(E('homeQuickInput').value,'빠른 입력'); assert.equal(shown,'');
});
await check('HTTP 200 clears unchanged quick input and opens chat',async()=>{
 code=200; E('homeQuickInput').value='성공 입력';await submit('homeQuickForm');await new Promise(r=>setTimeout(r,20));
 assert.equal(E('homeQuickInput').value,'');assert.equal(shown,'chat');
});
await check('New draft survives pending request and duplicate sends zero extra',async()=>{
 code=200;hold=true; E('chatInput').value='첫 입력';const n=posts.length;const completion=submit('chatForm');
 E('chatInput').value='새 초안';await submit('chatForm');assert.equal(posts.length,n+1);
 resolve();await completion;await new Promise(r=>setTimeout(r,20));assert.equal(E('chatInput').value,'새 초안');
});
await check('A failed request can be manually retried and clears only on HTTP 200',async()=>{
 hold=false; code=500; E('chatInput').value='같은 초안'; const n=posts.length;
 await submit('chatForm'); await new Promise(r=>setTimeout(r,20));
 assert.equal(E('chatInput').value,'같은 초안'); assert.equal(posts.length,n+1);
 code=200; await submit('chatForm'); await new Promise(r=>setTimeout(r,20));
 assert.deepEqual(posts.slice(n),['같은 초안','같은 초안']); assert.equal(E('chatInput').value,'');
});
await check('Source detail opens literally without adding a chat turn, and closes',async()=>{
 E('sourceSearchInput').value='sample'; E('sourceSearchRole').value='user';
 const n=posts.length; await submit('sourceSearchForm');
 const button=E('sourceSearchResults').children[0].children[1];
 assert.equal(button.textContent,'원문 보기');
 await button.onclick();
 assert.equal(E('sourceDetail').hidden,false);
 assert.equal(E('sourceDetailText').textContent,'<script>literal test</script>');
 assert.equal(posts.length,n);
 E('sourceDetailClose').onclick();
 assert.equal(E('sourceDetail').hidden,true);
 assert.equal(E('sourceDetailText').textContent,'');
});
await check('History browse is explicit literal and does not change chat',async()=>{
 const n=posts.length;await E('historyLoad').onclick();E('historyRoom').value='fixture';
 await E('historyOpen').onclick();assert.equal(E('historyMessages').children[0].children[0].children[0].textContent,'<img>saved history');
 assert.equal(posts.length,n);assert.equal(E('historyOlder').hidden,true);
 E('historyRoom').onchange();assert.equal(E('historyMessages').children.length,0);
});
await check('Document preview is literal, explicit and clears without chat mutation',async()=>{
 const n=posts.length;await E('docSearchLoad').onclick();E('docSearchFile').value='a'.repeat(32);
 await E('docSearchPreview').onclick();assert.equal(E('docSearchPreviewPanel').hidden,false);
 assert.equal(E('docSearchPreviewText').textContent,'<script>literal preview</script>');
 E('docSearchPreviewClose').onclick();assert.equal(E('docSearchPreviewPanel').hidden,true);
 assert.equal(E('docSearchPreviewText').textContent,'');assert.equal(posts.length,n);
});
await check('CSV preview renders cells literally and clears when closed',async()=>{
 const n=posts.length;csvPreview=true;await E('docSearchLoad').onclick();E('docSearchFile').value='a'.repeat(32);
 await E('docSearchPreview').onclick();const box=E('docSearchPreviewTable');
 assert.equal(box.hidden,false);assert.equal(box.children[0].children[0].children[0].children[0].textContent,'<img>');
 assert.equal(box.children[0].children[0].children[0].children[1].textContent,'=SUM(1,2)');
 assert.match(E('docSearchPreviewTableStatus').textContent,/일부/);E('docSearchPreviewClose').onclick();
 assert.equal(box.hidden,true);assert.equal(box.children.length,0);assert.equal(posts.length,n);csvPreview=false;
});
await check('Stored document search runs explicitly and never adds chat turns',async()=>{
 const n=posts.length;await E('docSearchLoad').onclick();
 const option=E('docSearchFile').children[1];assert.equal(option.value,'a'.repeat(32));
 E('docSearchFile').value=option.value; E('docSearchInput').value='literal';
 await submit('docSearchForm');
 const text=E('docSearchResults').children[0].children[0].children[0].textContent;
 assert.equal(text,'<img>literal document');assert.equal(posts.length,n);
 E('docSearchInput').oninput();assert.equal(E('docSearchResults').children.length,0);
});
await check('Document upload requires explicit confirmation and no extra chat turn',async()=>{
 const n=posts.length;const file=new File(['0123456789'],'test.txt');
 E('docSearchUploadFile').files=[file];
 await submit('docSearchUploadForm');assert.equal(uploadCount,0);
 globalThis.confirm=()=>true;
 await submit('docSearchUploadForm');assert.equal(uploadCount,1);
 assert.equal(E('docUploadStatus').textContent,'저장 확인: test.txt');
 assert.equal(posts.length,n);
 assert.equal(E('docSearchFile').value,'a'.repeat(32));
});
await check('Goal workspace saves explicit steps and records completion evidence without chat or jobs',async()=>{
 const n=posts.length;await E('goalLoad').onclick();E('goalTitle').value='가상 목표';E('goalSteps').value='조사\n검수';
 await submit('goalCreateForm');assert.equal(goalFixture.title,'가상 목표');assert.equal(E('goalTitle').value,'');
 assert.match(E('goalStatus').textContent,/등록/);assert.equal(E('goalNext').textContent,'다음 단계: 조사');
 E('goalEvidence').value='<img> 확인';await submit('goalFinishForm');assert.equal(goalFixture.steps[0].evidence,'<img> 확인');
 assert.equal(E('goalNext').textContent,'다음 단계: 검수');assert.equal(posts.length,n);
});
await check('Device status is explicit read-only and requires local token',async()=>{
 assert.equal(deviceCalls,0);
 await E('localDeviceRefresh').onclick();
 assert.equal(deviceCalls,0);
 E('serverToken').value='fixture-token';await E('testServer').onclick();
 assert.equal(deviceCalls,0);
 const n=posts.length;await E('localDeviceRefresh').onclick();
 assert.equal(deviceCalls,1);assert.equal(posts.length,n);
 assert.match(E('localDeviceStatus').textContent,/조회 당시/);
 assert.match(E('localDevicePairing').textContent,/연결됨/);
 assert.match(E('localDeviceAccessibility').textContent,/허용/);
 assert.match(E('localDeviceScreen').textContent,/미허용/);
 assert.match(E('localDeviceAuthority').textContent,/실행 권한 없음/);
});
await check('Device status rejects inconsistent authority and clears stale displayed permissions',async()=>{
 devicePayload={...devicePayload,executionAuthorized:true};
 await E('localDeviceRefresh').onclick();
 assert.match(E('localDeviceStatus').textContent,/확인할 수 없/);
 assert.equal(E('localDeviceAccessibility').textContent,'미확인');
 devicePayload={ok:true,pairing:'bound',monitor:'stale',accessibility:null,screenRecording:null,focus:'unavailable',remoteActionsEnabled:false,executionAuthorized:false};
 await E('localDeviceRefresh').onclick();
 assert.match(E('localDeviceMonitor').textContent,/오래됨/);
 assert.equal(E('localDeviceAccessibility').textContent,'미확인');
});
await check('Device status drops late response after connection change and refuses remote base',async()=>{
 devicePayload={ok:true,pairing:'bound',monitor:'fresh',accessibility:true,screenRecording:false,focus:'permission_ready',remoteActionsEnabled:false,executionAuthorized:false};
 deviceHold=true;const pending=E('localDeviceRefresh').onclick();
 E('serverUrl').value='https://fixture.example';await E('testServer').onclick();
 deviceResolve();await pending;deviceHold=false;
 assert.equal(E('localDeviceAccessibility').textContent,'미확인');
 const count=deviceCalls;await E('localDeviceRefresh').onclick();
 assert.equal(deviceCalls,count);assert.match(E('localDeviceAuthority').textContent,/실행 권한 없음/);
});
console.log(JSON.stringify({results,posts})); if(results.some(x=>!x[1]))process.exitCode=1;
