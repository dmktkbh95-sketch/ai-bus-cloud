# Open WebUI에서 HARU 내부 일정 승인하기

Open WebUI 관리 화면에서 `haru_schedule_action.py`를 Action 함수로 추가하고, 개인 계정이 쓰는 HARU 모델에 연결한다. HARU 서버와 Open WebUI에 같은 `HARU_TOKEN`을 설정한다. Open WebUI에는 개인 계정의 `HARU_WEBUI_USER_ID`와 `HARU_WEBUI_URL`도 설정한다. 기본 주소는 `http://127.0.0.1:8000`이다. Mac의 Docker에서 연결할 때는 HARU에 도달하는 `http://host.docker.internal:8000`을 사용한다.

대화에서 **HARU 내부 일정 승인**을 누르면 그 방의 승인 대기 작업이 표시된다. 여러 건이면 번호를 선택한다. 등록은 제목과 시간대가 있는 일시를, 취소는 대상 제목을 표시한다. 확인하면 HARU의 SQLite 일정에 한 번 반영된다. 확인 창을 닫거나 거절하면 제안은 대기 상태로 남는다. 실행 요청 후 연결이 끊기면 HARU의 작업 상태와 일정 목록에서 결과를 확인한다.

이 기능은 PR #5의 로컬 일정 서버를 기준으로 한다. 신뢰된 워커가 `approvals.stage_action()`으로 만든 제안이 필요하다. 워커와 클라이언트는 같은 대화방 식별자를 사용한다. Open WebUI용 식별자는 문서 Pipe와 같은 `sha256(json.dumps([user_id, chat_id]).encode()).hexdigest()`다. 계정 인증을 마친 서버에서 계산한다.

`GET /api/jobs/{id}/approval-preview`는 토큰 인증 후 대기 중인 일정의 종류, 제목·일시 또는 취소 대상, 대화방, 작업 ID와 내용 해시를 반환한다. 클라이언트는 확인 창에서 본 내용의 해시를 승인 요청에 전달한다. 승인 토큰은 Open WebUI 서버에서 실행 요청에 한 번 사용한다.

합성 일정과 실제 HARU HTTP 서버 및 SQLite를 사용하는 검사는 `personal-agent`에서 `python -B tests/test_webui_schedule_action.py`로 실행한다. 이 검사의 확인 창 응답은 테스트가 제공한다. 실기기 검증에서는 승인 전 일정 0건, 확인 후 1건, 재클릭 후 1건을 점검한다.
