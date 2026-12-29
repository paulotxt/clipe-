CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('file', 'url')),
    source_ref TEXT NOT NULL,
    language TEXT,
    -- Declaração de direitos: sem ela o projeto não existe.
    rights_basis TEXT NOT NULL CHECK (rights_basis IN ('own', 'authorized')),
    rights_note TEXT NOT NULL,
    rights_text TEXT NOT NULL CHECK (length(rights_text) > 0),
    rights_declared_at TEXT NOT NULL,
    -- Preenchidos pela ingestão.
    source_path TEXT,
    source_size INTEGER,
    source_mtime_ns INTEGER,
    source_sha256 TEXT,
    probe_json TEXT,
    created_at TEXT NOT NULL,
    CHECK (rights_basis = 'own' OR length(trim(rights_note)) > 0)
) STRICT;

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects (id),
    status TEXT NOT NULL
        CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    stage TEXT,
    progress REAL NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 1),
    message TEXT,
    error_code TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    interruptions INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
) STRICT;
CREATE UNIQUE INDEX one_active_job_per_project
    ON jobs (project_id) WHERE status IN ('queued', 'running');
CREATE INDEX jobs_queue ON jobs (status, created_at);

CREATE TABLE transcripts (
    project_id TEXT PRIMARY KEY REFERENCES projects (id),
    cache_key TEXT NOT NULL,
    path TEXT NOT NULL,
    language TEXT,
    model TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX transcripts_cache ON transcripts (cache_key);

-- Sinal de vida, para a tela saber se o worker está ligado.
CREATE TABLE worker_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pid INTEGER NOT NULL,
    seen_at REAL NOT NULL
) STRICT;
