// Read-only search controller: results are ephemeral and connection-bound.
export function createConversationSearch({getConnection,search,showStatus,showResults}) {
  let sequence=0;
  function reset(){
    sequence++;
    showResults([]);
    showStatus('');
  }
  async function run(query,role) {
    reset();
    const snapshot=getConnection(), ticket=sequence;
    const current=()=>{
      const now=getConnection();
      return ticket===sequence && now.connected && now.epoch===snapshot.epoch && now.base===snapshot.base;
    };
    if(!snapshot.connected){showStatus('먼저 서버를 연결하세요.');return;}
    showStatus('검색 중…');
    try{
      const result=await search(snapshot.base,query,role);
      if(!current())return;
      showResults(result.results);
      showStatus(result.results.length ? result.results.length+'건 · 저장된 대화 검색 결과' : '일치하는 대화를 찾지 못했어요.');
    }catch{
      if(current())showStatus('검색을 완료하지 못했어요. 연결과 검색어를 확인하세요.');
    }
  }
  return {run,reset};
}
