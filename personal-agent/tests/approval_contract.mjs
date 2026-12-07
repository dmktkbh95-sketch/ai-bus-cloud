import assert from 'node:assert/strict';
globalThis.location={origin:'https://localhost'};
const api=await import('../app/js/api.js');
api.setToken('test-only');
const base='https://localhost', hash='a'.repeat(64), job={id:7,state:'pending_approval',summary:'정해진 작업',actionHash:hash};
let count=0,calls=[],mode='normal';
function check(name,ok){assert.ok(ok,name);count++;console.log('PASS',name)}
globalThis.fetch=async(url,opts)=>{calls.push({url,body:JSON.parse(opts.body),headers:opts.headers});if(url.endsWith('/approve')){if(mode==='denied')return new Response(JSON.stringify({ok:false,error:'denied'}),{status:409});return new Response(JSON.stringify({ok:true,actionHash:mode==='changed'?'b'.repeat(64):hash,approvalToken:'fake-test-token'}));}if(mode==='network')throw Error('network');return new Response(JSON.stringify({ok:true,job:{id:7,state:'running'}}));};
await assert.rejects(api.approveAndRun(base,{...job,state:'queued'}));check('ordinary queued job cannot use approval path',calls.length===0);
await assert.rejects(api.approveAndRun(base,{...job,actionHash:''}));check('missing action hash blocks',calls.length===0);
let r=await api.approveAndRun(base,job);check('approve then run',calls.length===2&&calls[0].url.endsWith('/approve')&&calls[1].url.endsWith('/run'));
check('hash bound to approval',calls[0].body.expectedActionHash===hash);
check('token forwarded once',calls[1].body.approvalToken==='fake-test-token'&&calls[1].headers['X-Haru-Token']==='test-only');
check('actual server-shaped state returned',r.job.state==='running');
calls=[];mode='changed';await assert.rejects(api.approveAndRun(base,job));check('mismatched hash prevents run',calls.length===1);
calls=[];mode='denied';await assert.rejects(api.approveAndRun(base,job));check('approval rejection prevents run',calls.length===1);
calls=[];mode='network';await assert.rejects(api.approveAndRun(base,job));check('network error never retries run',calls.length===2);
console.log('Approval client mock contract: '+count+'/'+count+' passed. Server enforcement not tested.');
