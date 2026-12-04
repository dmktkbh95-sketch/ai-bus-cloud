const test=require("node:test"),assert=require("node:assert/strict"),{sanitize}=require("./live.js");
const e={id:"1",run_id:"r",time:"2026-12-04T09:00:00Z",agent:"ChatGPT",kind:"started",summary:"작업 시작",source:"https://github.com/dmktkbh95-sketch/ai-bus-cloud"};
test("keeps legitimate metadata",()=>{assert.equal(sanitize({version:1,events:[e]})[0].summary,e.summary)});
test("rejects fake kinds and duplicate ids",()=>{assert.throws(()=>sanitize({version:1,events:[{...e,kind:"pretend"}]}));assert.throws(()=>sanitize({version:1,events:[e,e]}))});
test("rejects invalid time and foreign link",()=>{assert.throws(()=>sanitize({version:1,events:[{...e,time:"bad"}]}));assert.throws(()=>sanitize({version:1,events:[{...e,source:"https://example.com"}]}))});
test("rejects secret-shaped content",()=>assert.throws(()=>sanitize({version:1,events:[{...e,summary:"ghp_12345678901234567890"}]})));
test("drops extra fields",()=>assert.equal(sanitize({version:1,events:[{...e,raw_prompt:"private"}]})[0].raw_prompt,undefined));
