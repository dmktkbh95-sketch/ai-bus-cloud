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
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversations (
  id          TEXT PRIMARY KEY,
  persona_id  TEXT NOT NULL DEFAULT 'default',   -- migrate: 예전 DB에 없음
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

-- 작업 큐: 서버가 재시작돼도 남는다. state는 queued → running → done|failed 순서로만 움직인다.
-- request_id가 같은 요청은 한 번만 실행된다(멱등). 유니크 인덱스는 migrate가 만든다.
CREATE TABLE IF NOT EXISTS jobs (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id       TEXT,
  conversation_id  TEXT,
  title            TEXT NOT NULL,
  state            TEXT NOT NULL DEFAULT 'queued'
                   CHECK (state IN ('queued', 'running', 'done', 'failed')),
  payload          TEXT NOT NULL DEFAULT '{}',
  error            TEXT,
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_jobs_state
  ON jobs (state, id DESC);

-- Actions are staged only by the trusted worker after guard validation.
-- No model output, token or raw action arguments are returned by GET /api/jobs.
CREATE TABLE IF NOT EXISTS job_actions (
  job_id         INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  action_json    TEXT NOT NULL,
  action_hash    TEXT NOT NULL,
  summary        TEXT NOT NULL,
  created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS job_approvals (
  job_id         INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  action_hash    TEXT NOT NULL,
  actor_hash     TEXT NOT NULL,
  token_hash     TEXT NOT NULL,
  expires_at     INTEGER NOT NULL,
  consumed_at    INTEGER
);

CREATE TABLE IF NOT EXISTS local_schedules (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  title          TEXT NOT NULL,
  starts_at      TEXT NOT NULL,
  active         INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
