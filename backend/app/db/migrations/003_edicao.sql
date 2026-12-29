-- O SQLite não altera um CHECK: cria a coluna nova, copia e troca o nome.
ALTER TABLE jobs ADD COLUMN task TEXT NOT NULL DEFAULT 'transcribe'
    CHECK (task IN ('transcribe', 'select', 'render'));
UPDATE jobs SET task = kind;
ALTER TABLE jobs DROP COLUMN kind;
ALTER TABLE jobs RENAME COLUMN task TO kind;
ALTER TABLE jobs ADD COLUMN render_json TEXT;

-- Cada mudança no plano de edição é uma versão nova; as antigas ficam.
CREATE TABLE clip_versions (
    id TEXT PRIMARY KEY,
    clip_id TEXT NOT NULL REFERENCES clips (id),
    number INTEGER NOT NULL,
    plan_json TEXT NOT NULL,
    plan_sha256 TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    preview_path TEXT,
    preview_sha256 TEXT,
    final_path TEXT,
    final_sha256 TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (clip_id, number)
) STRICT;
