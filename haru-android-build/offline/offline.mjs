const threads = new Map();
let seq = 0;
export async function offlineRequest(path, verb='GET', body) {
  if (verb === 'GET') {
    if (path === '/api/health') return {ok:true,app:'haru',version:'offline-demo',worker:{running:false},providers:{},db:{}};
    if (path === '/api/jobs') return {ok:true,jobs:[]};
    if (path === '/api/memories') return {ok:true,memories:[]};
    if (path === '/v1/models') return {data:[]};
    if (path === '/api/conversations') return {ok:true,conversations:[...threads.values()].map(t=>({id:t.id,title:t.title,messageCount:t.messages.length}))};
    const m = /^\/api\/conversations\/(demo-\d+)\/messages$/.exec(path);
    if (m) return {ok:true,messages:[...(threads.get(m[1])?.messages??[])]};
  }
  if (verb === 'POST' && path === '/api/chat' && typeof body?.message === 'string' && body.message.trim()) {
    const prior = threads.get(body.conversationId);
    const t = prior ?? {id:'demo-'+(++seq),title:body.message.slice(0,45),messages:[]};
    if (!prior && threads.size >= 20) threads.delete(threads.keys().next().value);
    const now=new Date().toISOString();
    t.messages.push({id:String(++seq),role:'user',content:body.message,created_date:now},{id:String(++seq),role:'assistant',content:'[예시 응답] 오프라인 화면 테스트예요. 실제 AI나 서버를 호출하지 않았어요.',created_date:now});
    if(t.messages.length>100) t.messages.splice(0,t.messages.length-100);
    threads.set(t.id,t);
    return {ok:true,conversationId:t.id};
  }
  throw Error('오프라인 체험에서는 이 작업을 실행하지 않습니다.');
}
