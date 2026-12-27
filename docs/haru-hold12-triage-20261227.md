# HARU 보류군 12건 트리아지 후속 (2026-12-27)

기준: `haru/staging` `8f44e13b`. 방법: 각 PR의 base...head 파일 목록을
staging 트리와 대조(동일/상이/부재)하고, 상이 파일은 staging 쪽이 상위
구현인지 diff로 확인했다. GitHub 쓰기 없음 — close는 후보 판정만 기록한다.
규칙 유지: #11 로컬 전용, #6은 #5 전체 PASS 전 통합 금지, 보안 게이트 유지.

| PR | 판정 | 근거 (staging 대비) | 잔여 가치 / 다음 행동 |
|---|---|---|---|
| #1 대시보드 크리에이터크루 케이스 | 선별 포팅 후보 (콘텐츠) | 4파일 중 3 상이(dashboard 진화), `CASE-STUDY.md` 부재, 케이스 요약 블록 없음 | 요약 블록+원고만 포팅 가능. 회사 포트폴리오 콘텐츠라 병휘 결정 후에만. HARU 코어 가치 낮음 |
| #5 one-use approval backend | 부분 흡수 · HOLD | 토큰 해시는 #277 병합, staging jobs 승인이 TTL·CAS·해시로 상위, shadow는 #275. 단 `approvals.py`(일정 stage/run_local)+`job_actions/job_approvals/local_schedules` 테이블은 staging 부재 | 실제 일정 호출자가 생기고 #5 전체 PASS 범위가 정해질 때만 재설계 포팅. 지금 포팅하면 호출자 없는 실행 권한(dead code) |
| #6 P0 regression gate | 흡수 후보 · 통합 금지 유지 | condition_challenge 본체+테스트 staging과 동일. `haru-p0` CI 잡만 staging ci.yml에 없음(test 잡 단일) | #5 전체 PASS 전 통합 금지 규칙상 손대지 않음. PASS 후에는 CI 잡 추가가 아니라 condition 테스트를 기존 test 잡에 편입하는 쪽이 맞음 |
| #10 AI-BUS read-only pilot | ISOLATE (유지) | 14파일 전부 staging 부재, 독립 레인 | 병행 레인 추가일 뿐 staging 빈틈 아님. one-job 파일럿을 명시적으로 원할 때만 재검토 |
| #11 shared-budget provider | 로컬 전용 유지 | `budgeted_pilot.py` 상이, 멀티프로바이더 테스트 부재 | 병휘 규칙: 로컬 전용. 포팅·병합 대상 아님 |
| #12 문서 스트림 완료 확인 | **선별 포팅 완료 (로컬)** | 구현(`done is True`)은 staging에 있으나 smoke는 done 없음/False/True만 커버. truthy 비불리언(`"false"`, `1`) 케이스 부재 | 이번 로컬 커밋으로 `test_stream_done_boolean.py` 추가. 병합 후 #12 close 후보 |
| #13 Open WebUI 문서 Pipe | 흡수 후보 (구형) | staging `haru_documents.py`는 HTTP 브리지 없는 로컬 검색 Pipe로 재설계됨(v0.3.0), 전용 테스트 `test_open_webui_local_search.py` 존재. #13 테스트는 구 HTTP Pipe 대상 | 잔여 없음. close 후보 |
| #15 Open WebUI 일정 Action | ISOLATE (유지) | #5 위에 쌓인 스택, staging에 schedule action·approvals 부재 | #5와 같은 조건(실호출자+#5 PASS) 전에는 포팅 금지. close는 #5 판정과 함께 |
| #16 OSS integration inventory | 흡수 후보 | 70파일 전부 staging 존재, 47 동일, 23 상이는 staging이 +797/-135로 상위 | 잔여 없음. EC2 배포 부분은 별도 결정 사항으로 이미 분리됨. close 후보 |
| #18 evidence learning pilot | 흡수 후보 | staging `evidence_model_scorecard.py`가 "Adapted from PR #18"로 서명 영수증까지 강화해 흡수, 전용 테스트 존재 | 잔여 없음(구 워크플로 추가는 CI 표면만 늘림). close 후보 |
| #34 AWS queue probe | 흡수 완료 · close 후보 | 6파일 전부 staging과 바이트 동일 (#276 포팅) | 잔여 0. close 후보 1순위 |
| #38 model onboarding core | 흡수 완료 · close 후보 | 20파일 중 19 동일, `credential_policy.py`는 staging이 사설IP 차단·loopback opt-in으로 상위 (#276 포팅+하드닝) | 잔여 0. close 후보 1순위 |

## 이번 로컬 구현 (#12 선별 포팅)

- `personal-agent/tests/test_stream_done_boolean.py` 신규 3테스트:
  truthy 비불리언 done(`"false"`/`"true"`/`1`/`[True]`/dict)은 완료가 아니고
  `stream_ended_before_done` + done 이벤트 없음, 불리언 true만 완료하고
  이후 데이터는 읽지 않음, 비불리언 뒤 true면 정상 완료.
- 검증: 대상 3/3 OK. 뮤테이션 확인 — `done is True`를 truthy 체크로
  바꾸면 5개 서브테스트 실패(테스트가 회귀를 실제로 잡음), 원복 완료.
- 실행/승인 권한 추가 없음, 합성 NDJSON만 사용.

## close 후보 요약 (실행은 병합 담당자/병휘 결정)

- 즉시 close 가능: #34, #38 (완전 흡수), #16, #18, #13 (상위 구현 존재)
- 병합 후 close: #12 (이번 테스트 커밋 병합 시)
- 유지: #5·#15 (조건부), #6 (통합 금지 규칙), #10 (격리), #11 (로컬 전용),
  #1 (콘텐츠 결정 대기)
