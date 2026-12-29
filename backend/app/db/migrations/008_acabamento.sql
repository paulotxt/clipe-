-- Projeto apagado perde os arquivos, mas a linha fica: o histórico de envios e a trava contra
-- vídeo repetido dependem dela.
ALTER TABLE projects ADD COLUMN deleted_at TEXT;
CREATE TRIGGER deleted_project_gets_no_job BEFORE INSERT ON jobs
WHEN EXISTS (SELECT 1 FROM projects WHERE id = NEW.project_id AND deleted_at IS NOT NULL) BEGIN
    SELECT RAISE(ABORT, 'project_deleted');
END;
CREATE TRIGGER deleted_project_resumes_no_job BEFORE UPDATE OF status ON jobs
WHEN NEW.status = 'queued'
    AND EXISTS (SELECT 1 FROM projects WHERE id = NEW.project_id AND deleted_at IS NOT NULL) BEGIN
    SELECT RAISE(ABORT, 'project_deleted');
END;

-- Visualizações digitadas pelo usuário. Uma linha por vídeo e rede; digitar de novo atualiza.
CREATE TABLE post_results (
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'tiktok')),
    final_sha256 TEXT NOT NULL,
    posted_on TEXT NOT NULL,
    views INTEGER NOT NULL CHECK (views >= 0),
    noted_on TEXT NOT NULL,
    PRIMARY KEY (platform, final_sha256),
    CHECK (noted_on >= posted_on)
) STRICT;
