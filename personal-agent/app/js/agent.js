// UI copy only. No simulated answers, no simulated task execution.
export function heroCopy(tasks, connected) {
  if (!connected) return {title:'연결을 기다리고 있어요',text:'설정에서 개인 서버를 연결해 주세요.'};
  const pending=tasks.filter(t=>t.state==='queued').length;
  const running=tasks.filter(t=>t.state==='running').length;
  return {title:running?'실행 중 '+running+'개':pending?'대기 중 '+pending+'개':'오늘도 함께해요',text:'실제 서버에 기록된 작업만 표시해요.'};
}
