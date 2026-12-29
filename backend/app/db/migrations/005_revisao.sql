-- O que o usuário quer para cada corte. A versão guarda o que foi gerado a partir daqui.
ALTER TABLE clips ADD COLUMN layout TEXT NOT NULL DEFAULT 'auto'
    CHECK (layout IN ('auto', 'center', 'blur'));
ALTER TABLE clips ADD COLUMN style TEXT NOT NULL DEFAULT 'cascata';
ALTER TABLE clips ADD COLUMN rejected_at TEXT;
-- Sobe quando muda algo que aparece no vídeo. A prévia só vale se for da mesma revisão.
ALTER TABLE clips ADD COLUMN video_rev INTEGER NOT NULL DEFAULT 0;
ALTER TABLE clip_versions ADD COLUMN clip_rev INTEGER NOT NULL DEFAULT 0;
UPDATE clips SET
    layout = coalesce((SELECT json_extract(plan_json, '$.layout') FROM clip_versions
                       WHERE clip_id = clips.id ORDER BY number DESC LIMIT 1), layout),
    style = coalesce((SELECT json_extract(plan_json, '$.style') FROM clip_versions
                      WHERE clip_id = clips.id ORDER BY number DESC LIMIT 1), style);

-- A aprovação vale para uma versão exata: vídeo, plano, original e textos.
CREATE TABLE approvals (
    id INTEGER PRIMARY KEY,
    clip_id TEXT NOT NULL REFERENCES clips (id),
    version_id TEXT NOT NULL REFERENCES clip_versions (id),
    preview_sha256 TEXT NOT NULL,
    plan_sha256 TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    texts_sha256 TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    revoked_at TEXT
) STRICT;
CREATE UNIQUE INDEX one_active_approval ON approvals (clip_id) WHERE revoked_at IS NULL;

-- A trava fica aqui, e não só no código: um erro em outra parte do programa não aprova nada.
-- O SQLite não calcula SHA-256: quem lê uma aprovação usa `review.approval`, que confere os textos.
CREATE TRIGGER approval_needs_current_version BEFORE INSERT ON approvals
WHEN NEW.revoked_at IS NOT NULL OR NOT EXISTS (
    SELECT 1 FROM clip_versions v JOIN clips c ON c.id = v.clip_id
    WHERE v.id = NEW.version_id AND c.id = NEW.clip_id
        AND v.number = (SELECT max(number) FROM clip_versions WHERE clip_id = c.id)
        AND v.clip_rev = c.video_rev AND c.rejected_at IS NULL
        AND v.preview_sha256 = NEW.preview_sha256
        AND v.plan_sha256 = NEW.plan_sha256
        AND v.source_sha256 = NEW.source_sha256
) BEGIN
    SELECT RAISE(ABORT, 'not_approvable');
END;
CREATE TRIGGER approval_only_falls BEFORE UPDATE ON approvals
WHEN OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL
    OR (NEW.id, NEW.clip_id, NEW.version_id, NEW.preview_sha256, NEW.plan_sha256,
        NEW.source_sha256, NEW.texts_sha256, NEW.approved_at)
    IS NOT (OLD.id, OLD.clip_id, OLD.version_id, OLD.preview_sha256, OLD.plan_sha256,
        OLD.source_sha256, OLD.texts_sha256, OLD.approved_at)
BEGIN
    SELECT RAISE(ABORT, 'approval_is_fixed');
END;
CREATE TRIGGER clip_change_revokes
AFTER UPDATE OF start_s, end_s, title, hook, texts_json, layout, style, rejected_at ON clips
WHEN (NEW.start_s, NEW.end_s, NEW.title, NEW.hook, NEW.texts_json, NEW.layout, NEW.style)
    IS NOT (OLD.start_s, OLD.end_s, OLD.title, OLD.hook, OLD.texts_json, OLD.layout, OLD.style)
    OR NEW.rejected_at IS NOT NULL
BEGIN
    UPDATE approvals SET revoked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE clip_id = NEW.id AND revoked_at IS NULL;
END;
CREATE TRIGGER clip_change_needs_preview
AFTER UPDATE OF start_s, end_s, hook, texts_json, layout, style ON clips
WHEN (NEW.start_s, NEW.end_s, NEW.hook, NEW.layout, NEW.style,
        json_extract(NEW.texts_json, '$.captions'))
    IS NOT (OLD.start_s, OLD.end_s, OLD.hook, OLD.layout, OLD.style,
        json_extract(OLD.texts_json, '$.captions'))
BEGIN
    UPDATE clips SET video_rev = video_rev + 1 WHERE id = NEW.id;
END;
CREATE TRIGGER new_version_revokes AFTER INSERT ON clip_versions BEGIN
    UPDATE approvals SET revoked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE clip_id = NEW.clip_id AND revoked_at IS NULL;
END;
CREATE TRIGGER version_change_revokes
AFTER UPDATE OF plan_json, plan_sha256, source_sha256, preview_sha256 ON clip_versions
WHEN (NEW.plan_json, NEW.plan_sha256, NEW.source_sha256, NEW.preview_sha256)
    IS NOT (OLD.plan_json, OLD.plan_sha256, OLD.source_sha256, OLD.preview_sha256)
BEGIN
    UPDATE approvals SET revoked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
    WHERE clip_id = NEW.clip_id AND revoked_at IS NULL;
END;
