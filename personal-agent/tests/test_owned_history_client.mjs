import assert from 'node:assert/strict';
import test from 'node:test';
const base='https://fixture.invalid';globalThis.location={origin:base};
const api=await import('../app/js/api.js');
const {createConversationHistory}=await import('../app/js/conversation-history.mjs');
test('strict authenticated list and exact page',async()=>{
 const old=globalThis.fetch;api.setToken('synthetic');let calls=0;
 try{globalThis.fetch=async(url,opts)=>{
  calls++;assert.equal(new URL(url).pathname,'/api/conversations/history');
  assert.equal(opts.headers['X-Haru-Token'],'synthetic');assert.equal(opts.cache,'no-store');
  if(calls===1)return new Response(JSON.stringify({ok:true,conversations:[{id:'mine',title:'test',updatedAt:'t'}]}));
  assert.equal(opts.method,'POST');assert.deepEqual(JSON.parse(opts.body),{conversationId:'mine',before:null});
  return new Response(JSON.stringify({ok:true,history:{conversationId:calls===2?'mine':'wrong',messages:[{messageId:1,role:'user',content:'<img>literal',createdAt:'t',truncated:false}],nextBefore:null}}));
 };
 assert.equal((await api.ownedHistoryList(base))[0].id,'mine');
 assert.equal((await api.ownedHistoryPage(base,'mine')).messages[0].content,'<img>literal');
 await assert.rejects(()=>api.ownedHistoryPage(base,'mine'));
 }finally{globalThis.fetch=old;}
});
test('history explicitly selects, paginates and discards stale connections',async()=>{
 let conn={connected:true,base,epoch:1},shown=[],waiting=[],calls=[];
 const c=createConversationHistory({getConnection:()=>conn,list:async()=>[{id:'mine'}],page:(...args)=>{calls.push(args);return new Promise(resolve=>waiting.push(resolve))},
 showList:()=>{},showPage:(x,older)=>shown.push([x,older]),showStatus:()=>{}});
 await c.open('mine');assert.equal(calls.length,0);await c.load();
 const one=c.open('mine');waiting[0]({messages:[{content:'recent'}],nextBefore:5});await one;
 const two=c.open('mine',true);assert.equal(calls[1][2],5);waiting[1]({messages:[{content:'older'}],nextBefore:null});await two;
 assert.equal(shown.at(-1)[0][0].content,'older');
 const old=c.open('mine');conn={connected:true,base,epoch:2};c.reset();waiting[2]({messages:[{content:'private stale'}],nextBefore:null});await old;
 assert.deepEqual(shown.at(-1),[[],false]);assert.ok(!JSON.stringify(shown).includes('private stale'));
});
