CREATE TABLE accounts (
    platform TEXT PRIMARY KEY CHECK (platform IN ('youtube', 'tiktok')),
    channel_id TEXT NOT NULL,
    title TEXT NOT NULL,
    handle TEXT NOT NULL,
    secret BLOB NOT NULL,  -- Tokens, criptografados pelo Windows.
    status TEXT NOT NULL CHECK (status IN ('connected', 'reconnect')),
    connected_at TEXT NOT NULL,
    checked_at TEXT NOT NULL
) STRICT;

-- Uma linha é a confirmação do usuário: o que vai, para onde e como. Isso nunca muda depois.
CREATE TABLE publications (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'tiktok')),
    clip_id TEXT NOT NULL REFERENCES clips (id),
    version_id TEXT NOT NULL REFERENCES clip_versions (id),
    approval_id INTEGER NOT NULL REFERENCES approvals (id),
    channel_id TEXT NOT NULL,
    channel_title TEXT NOT NULL,
    final_path TEXT NOT NULL,
    final_sha256 TEXT NOT NULL,
    texts_sha256 TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    privacy TEXT NOT NULL CHECK (privacy IN ('private', 'unlisted', 'public')),
    publish_at TEXT,
    made_for_kids INTEGER NOT NULL CHECK (made_for_kids IN (0, 1)),
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    paid_promotion INTEGER NOT NULL CHECK (paid_promotion IN (0, 1)),
    created_at TEXT NOT NULL,
    -- Daqui para baixo, o andamento.
    status TEXT NOT NULL CHECK (status IN ('pending', 'sending', 'processing', 'sent',
        'failed', 'cancelled', 'uncertain', 'removed')),
    message TEXT NOT NULL,
    error_code TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    session BLOB,  -- Endereço do envio, criptografado: quem o tem pode enviar no lugar do usuário.
    sent_bytes INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    last_part_sent INTEGER NOT NULL DEFAULT 0,  -- Depois disso, o vídeo pode já existir lá.
    video_id TEXT,
    remote_privacy TEXT,
    checks INTEGER NOT NULL DEFAULT 0,
    next_check_at TEXT,
    finished_at TEXT,
    CHECK (publish_at IS NULL OR privacy = 'private')
) STRICT;
-- O mesmo vídeo não vai duas vezes para o mesmo canal.
CREATE UNIQUE INDEX one_send_per_video ON publications (platform, channel_id, final_sha256)
    WHERE status NOT IN ('failed', 'cancelled', 'removed');

CREATE TRIGGER publication_needs_approval BEFORE INSERT ON publications
WHEN NEW.status <> 'pending' OR NOT EXISTS (
    SELECT 1 FROM approvals a JOIN clip_versions v ON v.id = a.version_id
    WHERE a.id = NEW.approval_id AND a.revoked_at IS NULL AND a.clip_id = NEW.clip_id
        AND a.version_id = NEW.version_id AND a.texts_sha256 = NEW.texts_sha256
        AND v.final_sha256 = NEW.final_sha256
) BEGIN
    SELECT RAISE(ABORT, 'not_approved');
END;
CREATE TRIGGER sending_needs_approval BEFORE UPDATE OF status ON publications
WHEN NEW.status = 'sending' AND OLD.status <> 'sending' AND (OLD.status <> 'pending' OR NOT EXISTS (
    SELECT 1 FROM approvals a JOIN clip_versions v ON v.id = a.version_id
    WHERE a.id = NEW.approval_id AND a.revoked_at IS NULL
        AND a.version_id = NEW.version_id AND a.texts_sha256 = NEW.texts_sha256
        AND v.final_sha256 = NEW.final_sha256
)) BEGIN
    SELECT RAISE(ABORT, 'not_approved');
END;
CREATE TRIGGER publication_never_goes_back BEFORE UPDATE OF status ON publications
WHEN NEW.status = 'pending' AND OLD.status <> 'pending' BEGIN
    SELECT RAISE(ABORT, 'publication_is_fixed');
END;
CREATE TRIGGER publication_is_fixed BEFORE UPDATE ON publications
WHEN (NEW.id, NEW.request_id, NEW.platform, NEW.clip_id, NEW.version_id, NEW.approval_id,
        NEW.channel_id, NEW.channel_title, NEW.final_path, NEW.final_sha256, NEW.texts_sha256,
        NEW.title, NEW.description, NEW.privacy, NEW.publish_at, NEW.made_for_kids,
        NEW.synthetic, NEW.paid_promotion, NEW.created_at)
    IS NOT (OLD.id, OLD.request_id, OLD.platform, OLD.clip_id, OLD.version_id, OLD.approval_id,
        OLD.channel_id, OLD.channel_title, OLD.final_path, OLD.final_sha256, OLD.texts_sha256,
        OLD.title, OLD.description, OLD.privacy, OLD.publish_at, OLD.made_for_kids,
        OLD.synthetic, OLD.paid_promotion, OLD.created_at)
BEGIN
    SELECT RAISE(ABORT, 'publication_is_fixed');
END;
CREATE TRIGGER fallen_approval_cancels AFTER UPDATE OF revoked_at ON approvals
WHEN NEW.revoked_at IS NOT NULL BEGIN
    UPDATE publications SET status = 'cancelled', error_code = 'not_approved',
        message = 'A aprovação caiu antes do envio. Nada foi enviado.',
        finished_at = NEW.revoked_at
    WHERE approval_id = NEW.id AND status = 'pending';
END;

-- Cota gasta por este programa, por dia do Google (meia-noite do Pacífico).
CREATE TABLE api_usage (
    day TEXT NOT NULL,
    bucket TEXT NOT NULL CHECK (bucket IN ('uploads', 'general')),
    units INTEGER NOT NULL,
    PRIMARY KEY (day, bucket)
) STRICT;
