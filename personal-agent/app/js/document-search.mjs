// Explicit read-only requests; list and results are discarded on connection change.
export function createDocumentSearch({getConnection,sources,search,preview,showStatus,showSources,showResults,showPreview=()=>{}}) {
  let generation=0, selection=0, known=[];
  const same=(snapshot)=>{const current=getConnection();return current.connected &&
    current.epoch===snapshot.epoch && current.base===snapshot.base;};
  function clearResults(){selection++;showResults([]);showPreview(null);showStatus('');}
  function reset(){generation++;known=[];clearResults();showSources([]);}
  async function load(){
    reset();
    const snapshot=getConnection(), ticket=generation;
    if(!snapshot.connected){showStatus('먼저 서버를 연결하세요.');return;}
    showStatus('문서 목록 확인 중…');
    try{
      const rows=await sources(snapshot.base);
      if(ticket!==generation||!same(snapshot))return;
      known=rows;showSources(rows);
      showStatus(rows.length?'최근 '+rows.length+'개 문서':'검색 가능한 저장 문서가 없습니다.');
    }catch{if(ticket===generation&&same(snapshot))showStatus('문서 검색 설정 또는 연결을 확인하세요.');}
  }
  async function run(id,query){
    clearResults();
    const snapshot=getConnection(), ticket=generation, chosen=selection;
    const current=()=>ticket===generation&&chosen===selection&&same(snapshot);
    if(!snapshot.connected||!known.some(item=>item.id===id)){showStatus('목록에서 문서를 선택하세요.');return;}
    showStatus('원문 확인 중…');
    try{
      const result=await search(snapshot.base,id,query);
      if(!current())return;
      showResults(result.snippets);
      showStatus((result.matched?'원문 검색 결과 · 생성형 답변 아님':'검색어와 일치하는 원문 없음')+
        (result.truncated?' · 앞 200,000자만 검색':'')+
        (!result.matched&&result.suggestions?.length?' · 비슷한 검색어: '+result.suggestions.join(', '):''));
    }catch{if(current())showStatus('문서 또는 검색어를 확인할 수 없습니다.');}
  }
  async function openPreview(id){
    clearResults();
    const snapshot=getConnection(),ticket=generation,chosen=selection;
    const current=()=>ticket===generation&&chosen===selection&&same(snapshot);
    if(!snapshot.connected||!known.some(item=>item.id===id)){showStatus('목록에서 문서를 선택하세요.');return;}
    showStatus('원문 확인 중…');
    try{
      const result=await preview(snapshot.base,id);
      if(!current())return;
      showPreview(result);
      showStatus(result.truncated?'원문 앞 4,000자 · 나머지는 검색으로 확인':'저장된 원문 미리보기');
    }catch{if(current())showStatus('문서 원문을 확인할 수 없습니다.');}
  }
  return {load,run,reset,clearResults,openPreview};
}
