// Read-only history pages, explicitly selected. No chat state mutation.
export function createConversationHistory({getConnection,list,page,showList,showPage,showStatus}){
 let generation=0, known=[], selected='',cursor=null;
 const same=s=>{const now=getConnection();return now.connected&&now.base===s.base&&now.epoch===s.epoch;};
 function clearPage(){generation++;selected='';cursor=null;showPage([],false);showStatus('');}
 function reset(){clearPage();known=[];showList([]);}
 async function load(){
  reset();const s=getConnection(),ticket=generation;
  if(!s.connected){showStatus('먼저 서버를 연결하세요.');return;}
  showStatus('대화 목록 확인 중…');
  try{const rows=await list(s.base);if(ticket!==generation||!same(s))return;
   known=rows;showList(rows);showStatus(rows.length?'최근 '+rows.length+'개 대화':'저장된 대화 없음');}
  catch{if(ticket===generation&&same(s))showStatus('대화 목록을 확인할 수 없어요.');}
 }
 async function open(id,older=false){
  if(!older)clearPage();
  if(!known.some(row=>row.id===id)||(older&&(selected!==id||cursor===null))){
   showStatus('목록에서 대화를 선택하세요.');return;
  }
  const s=getConnection(),ticket=++generation,before=older?cursor:null;
  if(!s.connected)return;
  selected=id;cursor=null;showPage([],false);showStatus('저장된 대화 확인 중…');
  try{const result=await page(s.base,id,before);if(ticket!==generation||!same(s))return;
   cursor=result.nextBefore;showPage(result.messages,cursor!==null);
   showStatus(result.messages.length?'저장된 대화 · 현재 채팅에는 추가하지 않음':'저장된 발언 없음');}
  catch{if(ticket===generation&&same(s))showStatus('대화 원문을 확인할 수 없어요.');}
 }
 return {load,open,reset,clearPage};
}
