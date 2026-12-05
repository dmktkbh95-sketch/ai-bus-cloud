# HARU 문서 질의응답

Open WebUI의 개인 계정에서 TXT 또는 Markdown 파일 한 개와 질문을 같이 보낸다. Pipe는 로그인 계정 소유의 파일 레코드에서 추출된 본문을 가져온다. HARU에 임시 업로드한 뒤 같은 대화방의 질문에 첨부 ID를 전달한다. HARU는 파일당 앞 1,200자를 읽는다. 답변에 포함되는 파일명과 해시는 모델에 제공한 발췌문을 가리킨다. 인용의 정확성은 원문과 대조해야 한다.

## 연결

1. 문서 스트리밍 수정이 포함된 HARU 서버에서 `HARU_V1_ATTACHMENTS=1`, 서버 토큰, 로컬 Ollama 모델을 설정한다.
2. Open WebUI 서버 프로세스에 같은 `HARU_TOKEN`과 개인 계정의 `HARU_WEBUI_USER_ID`를 설정한다. `HARU_WEBUI_URL` 기본값은 `http://127.0.0.1:8000`이다. Mac의 Docker에서 연결할 때는 HARU에 도달하는 `http://host.docker.internal:8000`을 사용한다.
3. Open WebUI 관리 화면의 Functions에서 `haru_documents.py`를 Pipe로 추가하고 활성화한다. 이 모델에서 파일 업로드를 켜고 내장 File Context를 끈다. 파일 추출과 시스템 작업 모델은 로컬 설정을 사용한다.
4. 저장된 대화에서 이 Pipe를 선택하고 텍스트 파일과 질문을 한 메시지로 보낸다. 다음 질문에서 같은 문서를 읽으려면 해당 파일을 선택한다. 질문·답변은 HARU 대화 이력에 저장된다.

Open WebUI가 파일을 처리한 뒤 서버에 보관하는 텍스트를 전달한다. HARU가 응답 헤더를 보내면 임시 사본을 삭제한다. Open WebUI 쪽 파일은 계속 사용할 수 있다. 프로세스 강제 종료, 업로드 응답 유실 또는 삭제 실패 시 HARU 사본이 남을 수 있다. 삭제 요청 실패 시 서버 로그에 첨부 ID를 기록한다.

## 실제 모델 확인

새 합성 문서에 임의의 표식과 날짜를 적고, 질문에는 표식을 넣지 않는다. 답변의 직접 인용을 파일과 대조한다. 별도 대화에서 파일에 없는 항목을 질문해 근거가 부족하다고 답하는지도 확인한다. 테스트 기록에는 Open WebUI 버전, Ollama 모델 ID와 digest, 답변과 원문 대조 결과를 남긴다.

연동 기준은 Open WebUI 커밋 `926f826`의 Pipe 인자, 서버가 검색 문맥을 추가하기 전에 보관하는 질문, 소유자별 파일 조회 API다. [Pipe](https://github.com/open-webui/open-webui/blob/926f826eaef6179c092a936eede6c7363e425975/backend/open_webui/functions.py) · [대화 처리](https://github.com/open-webui/open-webui/blob/926f826eaef6179c092a936eede6c7363e425975/backend/open_webui/utils/middleware.py) · [파일 조회](https://github.com/open-webui/open-webui/blob/926f826eaef6179c092a936eede6c7363e425975/backend/open_webui/models/files.py)
