-- O que a tarefa entrega: só a transcrição, ou também a escolha dos cortes.
ALTER TABLE jobs ADD COLUMN kind TEXT NOT NULL DEFAULT 'transcribe'
    CHECK (kind IN ('transcribe', 'select'));
ALTER TABLE jobs ADD COLUMN ai_model TEXT;
ALTER TABLE jobs ADD COLUMN ai_budget_usd REAL;
ALTER TABLE jobs ADD COLUMN ai_estimate_usd REAL;

-- Uma linha por chamada. Nasce com o custo estimado: se o worker cair, o gasto não some.
CREATE TABLE ai_calls (
    id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs (id),
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('started', 'ok', 'failed')),
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX ai_calls_job ON ai_calls (job_id);

-- Rodar de novo cria outra seleção; a anterior continua guardada.
CREATE TABLE selections (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects (id),
    job_id TEXT NOT NULL UNIQUE REFERENCES jobs (id),
    transcript_key TEXT NOT NULL,
    model TEXT NOT NULL,
    note TEXT NOT NULL,
    rejected_json TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX selections_project ON selections (project_id, created_at);

CREATE TABLE clips (
    id TEXT PRIMARY KEY,
    selection_id TEXT NOT NULL REFERENCES selections (id),
    position INTEGER NOT NULL,
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    hook TEXT NOT NULL,
    reason TEXT NOT NULL,
    risks TEXT NOT NULL,
    scores_json TEXT NOT NULL,
    text TEXT NOT NULL,
    UNIQUE (selection_id, position),
    CHECK (end_s > start_s)
) STRICT;
