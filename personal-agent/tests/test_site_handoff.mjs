// Include approval boundary cases in the existing offline Node suite.
import './test_action_hash_type.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {openHandoff, finishHandoff, cancelHandoff, allowedSites} from '../app/js/site-handoff.mjs';

const start = (site='jobs') => openHandoff({site, taskId:'task-1', nonce:'attempt-1', now:100});
const reply = {site:'jobs', taskId:'task-1', nonce:'attempt-1', outcome:'authenticated'};

for (const site of ['jobs','shop']) {
  test(site+' mock login resumes only its original task and awaits separate approval', () => {
    assert.ok(Object.hasOwn(allowedSites, site));
    const result = finishHandoff(start(site), {...reply,site}, 101);
    assert.equal(result.state, 'review_required');
    assert.equal(result.taskId, 'task-1');
    assert.equal(result.site, site);
    assert.equal(result.canExecute, false);
    assert.equal(finishHandoff(result, {...reply,site}, 102), result);
  });
}
test('wrong site, task or attempt cannot resume', () => {
  const flow = start();
  for (const bad of [{site:'shop'},{taskId:'task-2'},{nonce:'other'},{outcome:'unknown'}])
    assert.equal(finishHandoff(flow,{...reply,...bad},101),flow);
});
test('cancel and expiry cannot resume', () => {
  assert.equal(finishHandoff(start(),{...reply,outcome:'cancelled'},101).state,'cancelled');
  const cancelled=cancelHandoff(start());
  assert.equal(finishHandoff(cancelled,reply,102),cancelled);
  const expired=finishHandoff(start(),reply,600100);
  assert.equal(expired.state,'expired');
  assert.equal(finishHandoff(expired,reply,600101),expired);
});
test('reject unknown sites and invalid clocks', () => {
  assert.throws(() => start('constructor'));
  assert.throws(() => openHandoff({site:'shop',taskId:'t',nonce:'x',now:Infinity}));
  assert.equal(finishHandoff(start(),reply,90).state,'waiting_login');
});

test('page buttons resume mock sessions end to end with no external URL', async () => {
  const items=new Map();
  const nodes=Object.fromEntries(['title','status','actions'].map(key=>[key,{
    children:[], replaceChildren(){this.children=[];},append(el){this.children.push(el);},
  }]));
  const visited=[];
  Object.assign(globalThis,{
    addEventListener(){}, document:{getElementById:key=>nodes[key],createElement:()=>({})},
    sessionStorage:{getItem:key=>items.get(key),setItem:(key,value)=>items.set(key,value)},
    location:{search:'',assign:url=>visited.push(url),replace:url=>visited.push(url)},
  });
  const link = '../app/js/site-handoff-page.mjs';
  for (const [i,[site,label]] of Object.entries(allowedSites).entries()) {
    location.search='';
    await import(link+'?run='+i);
    nodes.actions.children.find(b=>b.textContent===label.label).onclick();
    assert.equal(visited.at(-1),'./site-handoff.html?mock-login='+site);
    location.search='?mock-login='+(site==='shop'?'jobs':'shop');
    await import(link+'?wrong='+i);
    assert.match(nodes.status.textContent,/일치하는 로그인 요청이 없어요/);
    location.search='?mock-login='+site;
    await import(link+'?login='+i);
    nodes.actions.children.find(b=>b.textContent==='모의 로그인 성공').onclick();
    assert.equal(visited.at(-1),'./site-handoff.html');
    location.search='';
    await import(link+'?back='+i);
    assert.equal(nodes.title.textContent,label.task);
    assert.match(nodes.status.textContent,/원래 작업의 승인 대기/);
  }
  assert.ok(visited.every(url=>url.startsWith('./site-handoff.html')));
});

import {makeReturnWake,registerReturnWake} from '../app/js/site-handoff-native-return.mjs';

const returnUrl='https://haru.example.test/app-return';
test('native return only requests a trusted status refresh for the current pending task',async()=>{
  let pending={requestId:'mock-r1',state:'waiting_login'};
  const calls=[];
  const handler=makeReturnWake({returnUrl,getPending:()=>pending,refreshFromServer:id=>calls.push(id)});
  for(const url of [returnUrl+'?authenticated=true',returnUrl+'#success','https://other.example.test/app-return',returnUrl+'/other','http://haru.example.test/app-return'])
    assert.equal(await handler({url}),false);
  assert.equal(await handler({url:returnUrl}),true);
  assert.deepEqual(calls,['mock-r1']);
  assert.equal(pending.state,'waiting_login');
  pending={...pending,state:'review_required'};
  assert.equal(await handler({url:returnUrl}),false);
});

test('overlapping warm and cold returns share one refresh, errors allow a later status check',async()=>{
  let fail;
  let checks=0;
  const handler=makeReturnWake({returnUrl,getPending:()=>({requestId:'r',state:'waiting_login'}),
    refreshFromServer:()=>{checks++;return checks===1?new Promise((_,reject)=>{fail=reject;}):undefined;}});
  const first=handler({url:returnUrl});
  const rejected=assert.rejects(first,/offline/);
  assert.equal(await handler({url:returnUrl}),false);
  fail(new Error('offline'));
  await rejected;
  assert.equal(await handler({url:returnUrl}),true);
  assert.equal(checks,2);
});

test('Capacitor adapter listens for warm and cold openings and removes listener on cleanup',async()=>{
  let warm;
  let removed=0;
  const seen=[];
  const remove=await registerReturnWake({
    async addListener(name,callback){assert.equal(name,'appUrlOpen');warm=callback;return {remove:()=>{removed++;}};},
    async getLaunchUrl(){return {url:returnUrl};},
  }, ({url})=>seen.push(url));
  await warm({url:returnUrl});
  assert.deepEqual(seen,[returnUrl,returnUrl]);
  await remove();
  assert.equal(removed,1);
});
