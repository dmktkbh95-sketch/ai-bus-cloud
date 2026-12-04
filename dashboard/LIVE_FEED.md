# 실시간 작업 관제 연결
현재는 실제 저장된 실행 시작/종료 기록을 보여주는 스냅샷과 실시간 읽기용 API를 제공한다. 현재 원격 읽기 토큰 및 워커 발행 연결은 미검증. 실제 응답 원문은 기존 discussions.json에서 보존한다. 이 이벤트 피드는 안전한 실행 메타데이터만 다룬다.
- 개인 Vercel 프로젝트의 전체 배포 인증 보호를 유지. 읽기 전용 fine-grained GitHub token은 소유자가 해당 private 저장소 1개, Contents Read only 범위 및 만료일을 지정해 발급하고 Vercel의 민감 환경 변수 AIBUS_GITHUB_READ_TOKEN에 직접 저장할 때만 활성화. 키 값 채팅/Drive/GitHub 기록 금지. 추가 권한은 별도 승인. 기존 connector 인증을 서버에서 재사용할 수 없으며, 새 토큰은 만들지 않았다.
- 브라우저에서 채팅 탭에서만 수동 시작, 보이는 동안 30초 조회, 연결 실패 시 중단. 자동 추론/유료 호출 없음. 토큰 단위 스트리밍이 아니라 저장된 이벤트 수신.
- 실제 작업자는 실행 단계 시작, 응답 수신, 검수, 종료를 이벤트로 기록한다. id/run_id/time/agent/kind/summary/source. 동일 ID 중복 금지, 원본 출처와 실제 시각 필수. 검증된 비민감 요약만. 회사 자료·개인 정보·API 키·프롬프트·모델 내부 사고 금지. 기존 예약 작업은 해당 파일을 실제 변경 이벤트 있을 때만 갱신. 갱신 전에 최신 브랜치 대조, 100개 상한 및 오래된 기록 별도 보관. 단순 대기 시 이벤트 추가 금지.
- 기존 로컬 워커 heartbeat/RESULT 미확인. 로컬 코드 배포나 발행 완료를 주장하지 않는다.
- Vercel Hobby 무료 한도 내 개인 비상업적 관제 목적으로만 사용. 한도 초과 시 조회 중단, 업그레이드 금지.

## 자동 복구 V2
채팅 탭 진입 시 자동 조회를 시작한다. 원본 API가 미설정/실패하면 기존 인증된 배포의 live-events.json을 읽고 마지막 검증 기록을 보존한다. 30초 간격으로 배포된 기록을 재조회하며, 서버 읽기 권한 미설정 시 원본 재시도는 15분 간격; 일시 오류는 1~15분 지수형 지연. 새로운 데이터가 실제로 기록·배포될 때에만 변경된다. 기존 연결 도구를 통해 검증된 이벤트를 저장·배포하는 경로는 신규 토큰 없이 사용 가능하나 자동 예약 배포 성공 및 원본 스트리밍은 별도 검증. 비용·인증 보호 범위 내에서만 운용한다.


## 2026-12-04 21:49 KST
홈과 AI 채팅에서 30초 자동 조회, 원본 이벤트 발생 시각과 조회 시각 분리. 실제 Mac heartbeat 및 검수 결과 추가. Vercel 읽기 토큰 미설정이므로 저장본 조회만 가능; Mac 발행→저장소 원본→인증된 API→브라우저 신규 이벤트 수신까지 실제 검증 전 실시간 연결 완료로 표기 금지. OpenAI 메타데이터 성공과 생성 비활성 상태 구분. 키·토큰 공개 금지.


## 최신 업무 피드
홈 상단에 실제 최근 활동 5건(펼치기 최대 10건), 5초 순환 강조, 30초 자동 조회, 원본 링크와 시간. 순환은 조회/실행을 의미하지 않는다. 실제 실행 신호는 원본 연결 성공 및 최근 2분 내 시작 이벤트 이후 종료/차단 없는 run만 표시. 워커 신규 시작/완료 발행 및 읽기 토큰 미설정 시 현재 실행 미확인 명시. 기존 인증 및 폴링 간격 유지. 실제 문제발굴 결과 6건을 고유 ID로 추가.


## 쉬운 업무명 및 최신 작업 결과
홈의 지금 하는 일은 사람이 이해할 수 있는 목적형 제목, 한글 팀 이름, 시간과 상태를 먼저 표시한다. 코드/오류 상세는 원본 링크로 유지한다. 최신 맥 결과 6건 및 후속 등록 업무 3건(반환 미확인)을 실제 근거로 반영. 신규 실행 신호 없이는 진행 중으로 표시하지 않는다. 새 작업은 고유 ID, 표시 제목, 원본 결과를 함께 등록하며 미확인 반환 목록은 다음 대조 시 갱신한다.


## 개인 저장소 라이브 발행 경로
live-feed 브랜치의 dashboard/live-events.json 전용 데이터 경로. Mac의 기존 .aibus-direct/results 파일에서 실제 작업 ID, 시간, 팀, 상태만 추출하고 허용 목록 한국어 제목으로 변환. 원본 output/회사 자료/키는 발행하지 않는다. Mac publisher는 15초 파일 조회, 변경 시 최대 30초 간격 GitHub CAS 쓰기, 실패 후 5분 후 재시도. 기본은 신규 결과 수신; 실제 시작을 보려면 선택적 로컬 start hook 설치 필요. 미설치 시 현재 업무 실행을 추측하지 않는다. 기존 main CI와 배포를 건드리지 않는 전용 브랜치. Vercel 읽기 전용 토큰 AIBUS_GITHUB_READ_TOKEN은 직접 설정 필요, Mac 기존 gh 인증 및 발행기 설치 필요. 실제 브라우저 수신 검증 전 LIVE 완료 아님. mac_live_publisher.py 및 test_mac_live_publisher.py 참조.


### Mac one-time installation
`mac_live_setup.py --install` runs only on macOS beside publisher source. Requires preexisting personal GitHub CLI authentication and a recognized bridge hash, locks and selftest before local hook patch, retains original backup, no worker restart or API policy changes. Adds start metadata before actual compute, not before registration. Independent launchd publisher reads actual files and verifies remote write readback. Setup is not executed from chat. Vercel env direct owner setup remains necessary. A setup error may leave the local hook or publisher file installed but does not prove launchd or live feed success; inspect before retry. Restore backed-up bridge only while worker idle, and unload publisher using `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/local.aibus.live-publisher.plist` if required. No raw model output or credentials in telemetry.


### 수신 장애 진단
서버 로그와 응답에 비밀 없는 연결 단계·HTTP 상태·수신 건수만 기록. GitHub raw 또는 base64 응답 지원. 상단에 연결 여부, 조회 및 마지막 원본 이벤트 시각 표시. 배포 시 실제 검증된 라이브 원본을 저장본으로 갱신하되 연결 성공으로 표기하지 않는다.


### 업무 중심 타임라인
홈에 실행 신호, 실제 결과 반환 시각, 팀/상태 필터, 구체적 결과, 다음 행동, 원본 링크, 기록된 실행시간·추가 비용을 표시한다. 이전 순환 강조는 제거. 최신 원본 8건의 실제 결과 JSON을 확인해 의미를 요약하고 초안과 결과 반환을 구분했다. 기록 없는 현재 실행·상세·후속 업무는 추정하지 않는다. 향후 실제 반환 원본 검수 시 operations.ticker_detail에 ID 단위 안전 요약과 근거를 갱신한다. Vercel 404 해결 여부는 별도.
