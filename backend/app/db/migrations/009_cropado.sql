-- O enquadramento "zoom" foi retirado no mesmo dia (D58). Este arquivo fica: já foi aplicado.
-- Enquadramento "zoom": imagem maior sobre o fundo desfocado, com as laterais cortadas.
-- O SQLite não troca um CHECK: a coluna é refeita, e as duas travas que a citam voltam iguais.
DROP TRIGGER clip_change_revokes;
DROP TRIGGER clip_change_needs_preview;
ALTER TABLE clips ADD COLUMN new_layout TEXT NOT NULL DEFAULT 'auto'
    CHECK (new_layout IN ('auto', 'center', 'blur', 'zoom'));
UPDATE clips SET new_layout = layout;
ALTER TABLE clips DROP COLUMN layout;
ALTER TABLE clips RENAME COLUMN new_layout TO layout;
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
