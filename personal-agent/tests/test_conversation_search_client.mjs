import assert from 'node:assert/strict';
import test from 'node:test';
const base='https://fixture.invalid';
globalThis.location={origin:base};
const api=await import('../app/js/api.js');

test('source search uses authenticated GET and encodes literal query', async()=>{
  api.setToken('synthetic-auth-token');
  const original=globalThis.fetch;
  try {
    globalThis.fetch=async(url,options)=>{
      const u=new URL(url);
      assert.equal(u.origin,base);
      assert.equal(u.pathname,'/api/conversations/search');
      assert.equal(u.searchParams.get('q'),'100% & 역할');
      assert.equal(u.searchParams.get('role'),'user');
      assert.equal(options.method,'GET');
      assert.equal(options.headers['X-Haru-Token'],'synthetic-auth-token');
      assert.equal(options.cache,'no-store');
      assert.equal(options.body,undefined);
      return new Response(JSON.stringify({ok:true,roleFilter:'user',results:[{
        conversationId:'a',conversationTitle:'fixture title',messageId:1,role:'user',
        snippet:'<script>synthetic</script>',createdAt:'fixture time'
      }],count:1}));
    };
    const result=await api.searchConversationSources(base,' 100% & 역할 ','user');
    assert.equal(result.results[0].snippet,'<script>synthetic</script>');
  } finally { globalThis.fetch=original; }
});

test('invalid request and mismatched results are rejected rather than displayed', async()=>{
  const original=globalThis.fetch; let calls=0;
  try{
    globalThis.fetch=async()=>{calls++;return new Response(JSON.stringify({
      ok:true,roleFilter:'user',count:1,results:[{role:'assistant'}]}));};
    await assert.rejects(()=>api.searchConversationSources(base,'x','unknown'));
    await assert.rejects(()=>api.searchConversationSources(base,' ','user'));
    await assert.rejects(()=>api.searchConversationSources(base,'x'.repeat(201),'user'));
    assert.equal(calls,0);
    await assert.rejects(()=>api.searchConversationSources(base,'x','user'));
    assert.equal(calls,1);
  }finally{globalThis.fetch=original;}
});

test('a stale response after a connection or query changes cannot appear', async()=>{
  const {createConversationSearch}=await import('../app/js/conversation-search.mjs');
  let connection={connected:true,epoch:1,base}; const visible=[]; const statuses=[];
  const pending=[];
  const controller=createConversationSearch({
    getConnection:()=>connection, search:(...args)=>new Promise(resolve=>pending.push({args,resolve})),
    showResults:rows=>visible.push(rows),showStatus:text=>statuses.push(text)
  });
  const old=controller.run('old','user');
  const fresh=controller.run('fresh','assistant');
  pending[1].resolve({results:[{snippet:'fresh'}]}); await fresh;
  pending[0].resolve({results:[{snippet:'old'}]}); await old;
  assert.deepEqual(visible.at(-1),[{snippet:'fresh'}]);
  const other=controller.run('other','user');
  connection={connected:true,epoch:2,base};
  controller.reset();
  pending[2].resolve({results:[{snippet:'private stale'}]});await other;
  assert.deepEqual(visible.at(-1),[]);
  assert.ok(!JSON.stringify(visible).includes('private stale'));
});
