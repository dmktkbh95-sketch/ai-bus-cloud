-- 하루 v0.1 스키마 — persona · 대화/메시지 · 기억 · 작업 큐(jobs)
-- 이미 만들어진 DB에도 안전하게 실행되도록 전부 IF NOT EXISTS를 쓴다.
-- 앱이 시작할 때마다 init_db()가 이 파일을 실행하고, 이어서 migrate()가 빠진 컬럼을 채운다.
-- (예전 DB에는 아래 주석 표시된 컬럼이 없을 수 있다 — migrate가 ALTER TABLE로 붙인다.)
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- 성격/정책: 모델을 갈아끼워도 이어지는 것의 기준점
CREATE TABLE IF NOT EXISTS persona (
  id          TEXT PRIMARY KEY,
  version     INTEGER NOT NULL DEFAULT 1,
  policy      TEXT NOT NULL DEFAULT '{}',   -- JSON: system_note 등
  body        TEXT NOT NULL DEFAULT '',     -- 사용자가 정한 인격(이름·성격·판단 원칙)
  theme       TEXT NOT NULL DEFAULT 'system', -- migrate: light | dark | system (화면 테마, 기본 system)
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversations (
  id          TEXT PRIMARY KEY,
  persona_id  TEXT NOT NULL DEFAULT 'default',   -- migrate: 예전 DB에 없음
  owner       TEXT,                              -- migrate: 예전 DB에 없음(대화방을 인증 주체와 묶는다 — 남의 방 id를 이어받지 않게)
  title       TEXT NOT NULL DEFAULT '새 대화',
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id  TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role             TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
  content          TEXT NOT NULL,
  provider         TEXT,
  model            TEXT,
  created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation
  ON messages (conversation_id, id);

-- 기억: consent=1(사용자 승인)만 프롬프트에 주입한다. 모델이 제안한 기억은 consent=0으로 저장만.
CREATE TABLE IF NOT EXISTS memories (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  scope       TEXT NOT NULL DEFAULT 'user',
  source      TEXT NOT NULL DEFAULT 'user',      -- migrate: user | model | ...
  consent     INTEGER NOT NULL DEFAULT 1,        -- migrate: 1=승인, 0=미승인
  body        TEXT NOT NULL UNIQUE,
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 작업 큐: 서버가 재시작돼도 남는다. state는 pending_approval → running → done|failed 순서로만 움직인다.
-- request_id가 같은 요청은 한 번만 실행된다(멱등). 유니크 인덱스는 migrate가 만든다.
-- 실행 게이트: approval_token은 사용자가 승인(/api/jobs/{id}/approve)할 때 발급되고,
--   approved_at이 있을 때만 /api/jobs/{id}/run이 pending_approval → running으로 열어 준다.
--   approved_hash는 승인 화면이 본 actionHash이며, /run이 실행 직전에 현재 해시와 다시 대조한다.
--   모델 출력은 이 필드들을 바꿀 수 없다.
-- 예전 DB(state DEFAULT 'queued' · CHECK에 queued)는 migrate()가 테이블을 새로 만들어 옮긴다
--   (SQLite는 CHECK 제약을 ALTER로 못 바꾼다). 기존 queued 행은 pending_approval로 이전된다.
CREATE TABLE IF NOT EXISTS jobs (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id       TEXT,
  conversation_id  TEXT,
  title            TEXT NOT NULL,
  state            TEXT NOT NULL DEFAULT 'pending_approval'
                   CHECK (state IN ('pending_approval', 'running', 'done', 'failed')),
  payload          TEXT NOT NULL DEFAULT '{}',
  error            TEXT,
  error_code       TEXT,                         -- migrate: 예전 DB에 없음(기계용 실패 사유 — recovery_unknown_result 등)
  approval_token   TEXT,                         -- migrate: 예전 DB에 없음(32자 내외 랜덤, 1회용)
  approved_at      TEXT,                         -- migrate: 예전 DB에 없음(사용자 승인 시각)
  approved_hash    TEXT,                         -- migrate: 예전 DB에 없음(승인 화면이 본 actionHash)
  approval_expires_at TEXT,                      -- migrate: 예전 DB에 없음(승인 유효 시각 UTC ISO, NULL=만료 없음)
  approval_consumed_at TEXT,                     -- migrate: 예전 DB에 없음(승인을 실제로 소비해 running을 연 시각 — running인데 NULL이면 비정상 행. 옛 행 구제는 attempt=0 행만: jobs.sweep_orphan_running)
  attempt          INTEGER NOT NULL DEFAULT 0,   -- migrate: 예전 DB에 없음(v0.4.0 — 실행 회차. /run이 running으로 올릴 때 +1)
  invalidated_reason TEXT,                       -- migrate: 예전 DB에 없음(v0.4.0 — 승인이 무효가 된 이유 code, 예: payload_changed)
  invalidated_at   TEXT,                         -- migrate: 예전 DB에 없음(v0.4.0 — 승인 무효화 시각 UTC ISO)
  result           TEXT,                         -- migrate: 예전 DB에 없음(워커가 저장한 응답 본문)
  started_at       TEXT,                         -- migrate: 예전 DB에 없음(워커가 처리를 시작한 시각 = 클레임 표시)
  finished_at      TEXT,                         -- migrate: 예전 DB에 없음(워커가 done/failed로 끝낸 시각)
  cancel_requested_at TEXT,                      -- migrate: 예전 DB에 없음(실행 중 취소 요청 시각 — 워커가 집어 failed로 정리)
  evidence         TEXT,                         -- migrate: 예전 DB에 없음(모델 호출의 최소 메타데이터 JSON — 원문 없음, API 비노출)
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_jobs_state
  ON jobs (state, id DESC);

-- 첨부 파일: 본문은 data/attachments/<id>/ 에 있고, DB에는 메타데이터만 둔다.
-- 소유자는 대화방과 같은 규칙(owner)이다. 글자 추출 결과의 상태를 그대로 남겨
-- "뽑지 못했는데 성공처럼 보이는" 일을 막는다.
CREATE TABLE IF NOT EXISTS attachments (
  id          TEXT PRIMARY KEY,              -- uuid4 hex 32자 = 저장 폴더 이름
  owner       TEXT,                          -- 대화방과 같은 소유자 값(token_... 또는 local)
  filename    TEXT NOT NULL,                 -- 사용자가 올린 이름(경로 문자 없음)
  mime        TEXT NOT NULL DEFAULT 'application/octet-stream',
  ext         TEXT NOT NULL DEFAULT '',      -- 소문자 확장자(.txt·.pdf·.png ...)
  size        INTEGER NOT NULL DEFAULT 0,    -- 원본 바이트 수
  sha256      TEXT,                          -- 원본 지문(중복 확인용, 원문 아님)
  text_status TEXT NOT NULL DEFAULT 'ok',    -- ok | metadata_only | unsupported
  text_code   TEXT,                          -- pdf_extract_unsupported · text_decode_failed 등
  text_chars  INTEGER NOT NULL DEFAULT 0,
  truncated   INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_attachments_owner
  ON attachments (owner, created_at DESC);
