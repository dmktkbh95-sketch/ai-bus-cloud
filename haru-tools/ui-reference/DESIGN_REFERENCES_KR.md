# HARU 디자인 수집·검수 v0.2
## 실제 앱 화면 코드: 신규 6개 출처
- [HuggingChat](https://github.com/huggingface/chat-ui): 대화 첫 화면·입력창·아티팩트 카드와 작업 질문 UI.
- [assistant-ui](https://github.com/assistant-ui/assistant-ui): 대화 흐름, 스크롤, 에이전트 활동 로그.
- [Home Assistant](https://github.com/home-assistant/frontend): 대시보드 탐색, 빈 상태, 로그 뷰어와 연결 안내.
- [Uptime Kuma](https://github.com/louislam/uptime-kuma): 상태판, 로딩 진척, 새로고침과 실제 상태 구분.
- [Dashy](https://github.com/lissy93/dashy): 빠르게 스캔하는 모바일형 요약과 상태 표시.
- [coss/ui](https://github.com/cosscom/ui): 채팅에서 최신 메시지로 이동, 전달 상태, 작업 메뉴.

출처는 코드+라이선스 목록에 커밋·파일 SHA로 고정. 저장소 라이선스 원문·NOTICE를 ZIP에 포함. 다른 라이선스가 붙은 하위 디렉터리와 실행·설치 파일은 뺀다. 사용 허가 판단은 실제 채택 직전 파일 단위로 검토한다.

## 상용 앱: 공개 디자인 패턴만 참고
- [Linear 모바일](https://linear.app/changelog/2025-10-16-mobile-app-redesign): 인박스와 개별 작업 상태를 한 줄에서 비교한다.
- [Todoist Today](https://www.todoist.com/help/articles/use-the-today-view-vaTpTAHF): 다 할 일을 나열하기 전에 올바른 다음 행동을 보여준다.
- [Claude Projects](https://www.anthropic.com/news/projects): 대화와 기억/자료를 프로젝트 맥락으로 묶는다.
- [Base44](https://base44.com/lp-en/builder): 홈 메시지는 크고 한 가지, 관제는 속도와 명확성 우선.
브랜드, 문구, 이미지, 소스 복사 없음. 공개 디자인 의도만 HARU 자체 언어로 재구성.

## 자동화 동작
`python3 harvest.py --output candidate-sources.zip`는 승인한 6개 저장소만 새로 조회해 검토 후보 ZIP을 만든다. 라이선스/NOTICE가 바뀌면 해당 출처를 묶음에 싣지 않고 중단 상태를 기록한다. 동일 소스는 같은 source_content_id. 외부 소스 실행·패키지 설치·계정 접근·UI 자동 반영·배포 없음.

## 첫 적용 기준: 관제 모바일 첫 화면
첫 줄에 마지막 실제 수신 시각, 두 번째에 가장 최근에 확인된 변화, 세 번째에 실제 값이 있는 차트 하나. 첫 연결 전엔 빈 카드/가짜 0을 숨김. 끊긴 뒤에는 기존 실제 값을 보존하고 ‘갱신 지연’을 분리. 승인 필요는 존재하는 경우만 강조하며 기존 승인 계약 변경 없음.
