import assert from 'node:assert/strict';
import test from 'node:test';
const base='https://fixture.invalid', id='a'.repeat(32);
globalThis.location={origin:base};
const api=await import('../app/js/api.js');
const {createDocumentSearch}=await import('../app/js/document-search.mjs');
test('native document API uses authenticated no-store requests and rejects malformed result',async()=>{
  api.setToken('synthetic');const previous=globalThis.fetch;let calls=0;
  try{
    globalThis.fetch=async(url,options)=>{
      calls++;assert.equal(options.headers['X-Haru-Token'],'synthetic');assert.equal(options.cache,'no-store');
      if(calls===1){assert.equal(new URL(url).pathname,'/api/document-search/sources');assert.equal(options.method,'GET');
        return new Response(JSON.stringify({ok:true,sources:[{id,filename:'a.txt',size:3}]}));}
      assert.equal(new URL(url).pathname,'/api/document-search');assert.equal(options.method,'POST');
      assert.deepEqual(JSON.parse(options.body),{attachmentId:id,query:'word'});
      return new Response(JSON.stringify({ok:true,matched:true,truncated:false,snippets:calls===2?[{line:1,text:'<img>literal'}]:[{line:0,text:'bad'}]}));
    };
    assert.equal((await api.documentSearchSources(base))[0].id,id);
    assert.equal((await api.searchDocument(base,id,'word')).snippets[0].text,'<img>literal');
    await assert.rejects(()=>api.searchDocument(base,id,'word'));
    await assert.rejects(()=>api.searchDocument(base,'bad','word'));
    assert.equal(calls,3);
  }finally{globalThis.fetch=previous;}
});
test('no unlisted document request or late result after selection or connection changes',async()=>{
  let connection={connected:true,epoch:1,base};const shown=[],calls=[],pending=[];
  const c=createDocumentSearch({getConnection:()=>connection,sources:async()=>[{id}],
    search:(...args)=>{calls.push(args);return new Promise(resolve=>pending.push(resolve));},
    showStatus:()=>{},showSources:()=>{},showResults:r=>shown.push(r)});
  await c.run(id,'word');assert.equal(calls.length,0);
  await c.load();const old=c.run(id,'old');c.clearResults();const fresh=c.run(id,'new');
  pending[1]({matched:true,truncated:false,snippets:[{text:'fresh'}]});await fresh;
  pending[0]({matched:true,truncated:false,snippets:[{text:'stale'}]});await old;
  assert.equal(shown.at(-1)[0].text,'fresh');
  const late=c.run(id,'late');connection={connected:true,epoch:2,base};c.reset();
  pending[2]({matched:true,truncated:false,snippets:[{text:'private late'}]});await late;
  assert.deepEqual(shown.at(-1),[]);assert.ok(!JSON.stringify(shown).includes('private late'));
});

test('preview explicit no-store POST and wrong identity fail closed',async()=>{
 const previous=globalThis.fetch;api.setToken('synthetic');let bad=false;
 try{
  globalThis.fetch=async(url,opts)=>{
   assert.equal(new URL(url).pathname,'/api/document-search/preview');
   assert.equal(opts.method,'POST');assert.equal(opts.cache,'no-store');
   assert.equal(opts.headers['X-Haru-Token'],'synthetic');
   assert.deepEqual(JSON.parse(opts.body),{attachmentId:id});
   return new Response(JSON.stringify({ok:true,preview:{attachmentId:bad?'b'.repeat(32):id,filename:'test.txt',text:'<img>literal',truncated:false}}));
  };
  assert.equal((await api.previewDocument(base,id)).text,'<img>literal');
  bad=true;await assert.rejects(()=>api.previewDocument(base,id));
 } finally{globalThis.fetch=previous;}
});
test('preview requires source selection and drops stale results',async()=>{
 let connection={connected:true,epoch:1,base};const shown=[],pending=[];
 const c=createDocumentSearch({getConnection:()=>connection,sources:async()=>[{id}],
  search:async()=>({matched:false,truncated:false,snippets:[]}),preview:()=>new Promise(r=>pending.push(r)),
  showStatus:()=>{},showSources:()=>{},showResults:()=>{},showPreview:r=>shown.push(r)});
 await c.openPreview(id);assert.equal(pending.length,0);
 await c.load();const old=c.openPreview(id);c.clearResults();const next=c.openPreview(id);
 pending[1]({text:'fresh'});await next;pending[0]({text:'stale'});await old;
 assert.equal(shown.at(-1).text,'fresh');
 const late=c.openPreview(id);connection={connected:true,epoch:2,base};c.reset();
 pending[2]({text:'private late'});await late;assert.equal(shown.at(-1),null);
 assert.ok(!JSON.stringify(shown).includes('private late'));
});

test('native spelling suggestions are separate from matches and never auto-searched',async()=>{
 const previous=globalThis.fetch;let calls=0;api.setToken('synthetic');
 try{
  globalThis.fetch=async(url,opts)=>{
   calls++;assert.equal(new URL(url).pathname,'/api/document-search');
   return new Response(JSON.stringify({ok:true,matched:calls===2,truncated:false,snippets:calls===2?[{line:1,text:'literal'}]:[],suggestions:['schedule']}));
  };
  const result=await api.searchDocument(base,id,'scheduel');
  assert.equal(result.matched,false);assert.deepEqual(result.suggestions,['schedule']);assert.equal(calls,1);
  await assert.rejects(()=>api.searchDocument(base,id,'schedule'));
  assert.equal(calls,2);
 }finally{globalThis.fetch=previous;}
});

test('CSV table response rejects oversized or invalid literal cells',async()=>{
 const previous=globalThis.fetch;let table={rows:[['<img>','=SUM(1,2)']],truncated:false};
 try{
  globalThis.fetch=async()=>new Response(JSON.stringify({ok:true,preview:{attachmentId:id,filename:'fixture.csv',text:'raw',truncated:false,table}}));
  assert.equal((await api.previewDocument(base,id)).table.rows[0][0],'<img>');
  table={rows:[['x'.repeat(161)]],truncated:false};await assert.rejects(()=>api.previewDocument(base,id));
  table={rows:Array.from({length:13},()=>['x']),truncated:false};await assert.rejects(()=>api.previewDocument(base,id));
  table={rows:[[5]],truncated:false};await assert.rejects(()=>api.previewDocument(base,id));
 }finally{globalThis.fetch=previous;}
});
