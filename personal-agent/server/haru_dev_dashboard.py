"""A read-only dashboard bound to loopback."""

import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


PAGE = """<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>HARU 개발 현황</title>
<style>
body { margin: 0 auto; max-width: 62rem; padding: 2rem 1rem; background: #f3f5f3;
       color: #152820; font: 1rem/1.5 system-ui, sans-serif; }
h1 { margin-bottom: .25rem; }
p { color: #41574a; }
.grid { display: grid; grid-template-columns: repeat(auto-fit,minmax(15rem,1fr)); gap: 1rem; }
section { background: #fff; padding: 1rem; border: 1px solid #cad7cc; border-radius: .75rem; }
h2 { margin: 0 0 .5rem; font-size: 1.1rem; }
ul { margin: 0; padding-left: 1.2rem; }
li { overflow-wrap: anywhere; }
</style>
<h1>HARU 개발 현황</h1>
<p id="updated" role="status">상태를 불러오는 중</p>
<div class="grid">
  <section><h2>작업 상태</h2><ul id="counts"></ul></section>
  <section><h2>예산</h2><ul id="budget"></ul></section>
  <section><h2>최근 작업</h2><ul id="tasks"></ul></section>
  <section><h2>모델별 성과</h2><ul id="models"></ul></section>
  <section><h2>오류</h2><ul id="errors"></ul></section>
</div>
<script>
const states = {ready:"대기",leased:"실행 중",awaiting_review:"검수 대기",
                review_required:"확인 필요",completed:"검수 완료"};
function render(id, rows) {
  document.getElementById(id).replaceChildren(...(rows.length ? rows : ["기록 없음"]).map(row => {
    const li = document.createElement("li");
    li.textContent = row;
    return li;
  }));
}
async function refresh() {
  const updated = document.getElementById("updated");
  try {
    const response = await fetch("/api/status", {cache:"no-store"});
    if (!response.ok) throw new Error("unavailable");
    const status = await response.json();
    const latest = status.worker;
    updated.textContent = latest
      ? `워커 ${states[latest.state] || latest.state} · 최근 기록 ${new Date(latest.observed_at * 1000).toLocaleTimeString("ko")}`
      : "워커 실행 기록 없음";
    render("counts", [
      `독립 검수 완료 ${status.throughput.reviewed_total}건 · 최근 1시간 ${status.throughput.reviewed_last_hour}건`,
      ...Object.entries(status.counts).filter(([state]) => state !== "completed")
        .map(([state,n]) => `${states[state] || state} ${n}건`)]);
    render("tasks", status.tasks.map(t => `${t.id} · ${states[t.state] || t.state}`));
    render("errors", status.errors.map(e => `${e.task} · ${e.kind}`));
    render("models", status.models.map(m =>
      `${m.model} · 호출 ${m.calls} · 응답 ${m.returned} · 개발 검수 완료 ${status.reviewed_by_model[m.model] || 0}`));
    const shared = status.shared_budget;
    render("budget", [`이 워커의 유료 지출 ${status.worker_paid_krw}원`,
      ...(shared ? [`공유 원장 일 ${shared.day_charged_or_reserved_krw} / 2,000원`,
                    `월 ${shared.month_charged_or_reserved_krw} / 30,000원`,
                    `미정산 또는 초과 ${shared.unreconciled_or_overrun}건`] : ["공유 원장 조회 불가"])]);
  } catch (error) {
    updated.textContent = "상태 연결이 끊겼습니다. 표시된 수치는 마지막 조회값입니다.";
  }
}
refresh();
setInterval(refresh, 5000);
</script>
</html>"""


def serve_dashboard(snapshot, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hostname = self.headers.get("Host", "")
            if hostname not in (f"127.0.0.1:{server.server_port}", f"localhost:{server.server_port}"):
                self.send_error(403)
                return
            if self.path == "/":
                data = PAGE.encode()
                content_type = "text/html; charset=utf-8"
            elif self.path == "/api/status":
                try:
                    data = json.dumps(snapshot()).encode()
                except (ValueError, OSError, sqlite3.Error):
                    self.send_error(503)
                    return
                content_type = "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; "
                             "script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
