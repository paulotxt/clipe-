-- Procurar também jogadas sem fala, olhando quadros do vídeo (D69). Só quando o usuário pede.
ALTER TABLE jobs ADD COLUMN plays INTEGER NOT NULL DEFAULT 0 CHECK (plays IN (0, 1));
