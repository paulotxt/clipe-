-- Anotação do usuário: "este vídeo eu já postei no TikTok". O Clipper não envia nem confere.
CREATE TABLE tiktok_marks (
    final_sha256 TEXT PRIMARY KEY,
    clip_id TEXT NOT NULL REFERENCES clips (id),
    marked_at TEXT NOT NULL
) STRICT;
