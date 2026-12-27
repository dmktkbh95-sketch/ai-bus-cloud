import assert from 'node:assert/strict';
import test from 'node:test';
const base='https://fixture.invalid';
globalThis.location={origin:base};
const api=await import('../app/js/api.js');
test('prepare bounded UTF-8 text without network, and reject unsupported input',async()=>{
  let called=0;const previous=globalThis.fetch;globalThis.fetch=()=>{called++;throw Error('unexpected');};
  try{
    const f=new File(['일정'],'fixture.txt');
    const prepared=await api.prepareDocumentUpload(f);
    assert.equal(Buffer.from(prepared.content_b64,'base64').toString('utf8'),'일정');
    for(const bad of [new File(['x'],'fixture.pdf'),new File([' '],'fixture.txt'),new File([new Uint8Array([255])],'fixture.txt'),new File(['x\0'],'fixture.txt'),new File(['x'.repeat(2*1024*1024+1)],'fixture.txt')])
      await assert.rejects(()=>api.prepareDocumentUpload(bad));
    assert.equal(called,0);
  }finally{globalThis.fetch=previous;}
});
test('save explicit prepared original to exact server, no retry on mismatch',async()=>{
  const previous=globalThis.fetch;let calls=0;
  const f=new File(['sample'],'fixture.txt'),prepared=await api.prepareDocumentUpload(f);
  api.setToken('synthetic');
  try{
    globalThis.fetch=async(url,options)=>{
      calls++;
      assert.equal(url,base+'/api/document-search/upload');
      assert.equal(options.method,'POST');assert.equal(options.headers['X-Haru-Token'],'synthetic');
      assert.equal(options.cache,'no-store');assert.deepEqual(JSON.parse(options.body),prepared);
      return new Response(JSON.stringify({ok:true,source:{id:'a'.repeat(32),filename:prepared.filename,size:calls===1?f.size:0}}),{status:201});
    };
    assert.equal((await api.storeDocumentUpload(base,prepared,f.size)).id,'a'.repeat(32));
    await assert.rejects(()=>api.storeDocumentUpload(base,prepared,f.size));
    assert.equal(calls,2);
  }finally{globalThis.fetch=previous;}
});
