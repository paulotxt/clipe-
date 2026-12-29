-- Anotação do usuário: "este vídeo eu já postei no YouTube, à mão". O Clipper não confere.
CREATE TABLE youtube_marks (
    final_sha256 TEXT PRIMARY KEY,
    clip_id TEXT NOT NULL REFERENCES clips (id),
    marked_at TEXT NOT NULL
) STRICT;
-- Quando o usuário pretende postar. É só um lembrete: nada aqui envia, por isso não fica em
-- `publications`, que é lida por quem envia.
CREATE TABLE post_plans (
    clip_id TEXT NOT NULL REFERENCES clips (id),
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'tiktok')),
    planned_at TEXT NOT NULL,  -- Em UTC.
    PRIMARY KEY (clip_id, platform)
) STRICT;
