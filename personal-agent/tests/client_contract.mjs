// Actual HTTP client contract test against a local server; model response is synthetic.
import assert from 'node:assert/strict';
const base=process.env.TEST_HARU_BASE, token=process.env.TEST_HARU_TOKEN;
if(!base||!token) throw Error('test harness required');
globalThis.location={origin:base};
const api=await import('../app/js/api.js');
let n=0;function check(name,value){assert.ok(value,name);n++;console.log('PASS',name);}
await assert.rejects(api.health(base),e=>e.status===401);check('no token -> 401',true);
api.setToken('wrong');await assert.rejects(api.health(base),e=>e.status===401);check('wrong token -> 401',true);
api.setToken(token);const h=await api.health(base);check('authenticated health',h.ok&&h.policy.externalAllowed===false);
await assert.rejects(api.health(base,'candidate-wrong'),e=>e.status===401);check('candidate token checked without replacing active token',(await api.health(base)).ok);
assert.throws(()=>api.resolveBase('', 'http://192.168.1.3:8000'));check('implicit remote cleartext origin rejected',true);
check('no seeded jobs',(await api.jobs(base)).jobs.length===0);
check('memory persisted',(await api.addMemory(base,'커피는 아메리카노')).memory.consent===1);
let suggestion=(await api.request(base,'/api/memories','POST',{text:'승인 필요',source:'model'})).memory;
check('model suggestion unapproved',suggestion.consent===0);
check('approved memory same ID',(await api.approveMemory(base,suggestion)).memory.id===suggestion.id);
check('approval persisted',(await api.memories(base)).memories.find(m=>m.id===suggestion.id).consent===1);
const c='conv_client_contract';
const chat=await api.chatComplete({serverUrl:base,message:'내 커피 취향은?',conversationId:c,localModel:'qwen2.5:7b-instruct'});
check('real HTTP chat via fake Ollama',chat.reply==='로컬 응답입니다.'&&chat.provider==='ollama');
check('conversation ID retained',chat.conversationId===c);
await api.chatComplete({serverUrl:base,message:'다시 알려줘',conversationId:c,localModel:'qwen2.5:7b-instruct'});
check('conversation history fetched',(await api.messages(base,c)).messages.length===4);
const payload={requestId:'test-request-1',conversationId:c,message:'브리핑 정리'};
const first=await api.createJob(base,payload), second=await api.createJob(base,payload);
check('pending_approval job',first.job.state==='pending_approval'&&/^[a-f0-9]{64}$/.test(first.job.actionHash||''));check('duplicate job idempotent',first.job.id===second.job.id&&second.created===false);
check('server is source of job list',(await api.jobs(base)).jobs.length===1);
await api.deleteMemory(base,suggestion.id);check('memory removed on server',!(await api.memories(base)).memories.some(m=>m.id===suggestion.id));
await assert.rejects(api.persona(base),e=>e.status===404);check('v0.1.1 persona unavailable, not simulated',true);
assert.throws(()=>api.resolveBase('http://192.168.1.3:8000'));check('remote HTTP rejected',true);
assert.throws(()=>api.resolveBase('https://user:pass@host.example'));check('URL userinfo rejected',true);
// v0.1.2 client contract only: validate HTTP verb/body without claiming real persona server.
const original=globalThis.fetch;let captured;try{globalThis.fetch=async(url,opts)=>{captured={url,opts};return new Response(JSON.stringify({ok:true,persona:{body:'차분한 하루',version:2}}));};const saved=await api.savePersona(base,'차분한 하루');check('persona PUT client request shape (mock)',captured.url.endsWith('/api/persona')&&captured.opts.method==='PUT'&&JSON.parse(captured.opts.body).body==='차분한 하루'&&saved.persona.version===2);}finally{globalThis.fetch=original;}
console.log('Client contract: '+n+'/'+n+' passed (one persona request mock; v0.1.2 server unverified).');
