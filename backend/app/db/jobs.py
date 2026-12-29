"""Fila. Toda mudança de estado confere o estado anterior no próprio SQL."""

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass

from app.core.errors import ClipperError
from app.db.database import now, transaction

MAX_INTERRUPTIONS = 3


@dataclass(frozen=True)
class SelectOrder:
    """Pedido de escolha de cortes. Sem ele, a tarefa só transcreve."""

    model: str
    budget_usd: float
    plays: bool = False  # Procura também jogadas sem fala, olhando quadros do vídeo.
    then: "RenderOrder | None" = None  # Vídeos a gerar assim que a escolha terminar.


@dataclass(frozen=True)
class RenderOrder:
    """Pedido de vídeo. `position` vazio gera todos os cortes da última seleção."""

    quality: str  # preview ou final
    layout: str | None = None  # Vazio: mantém o do corte.
    position: int | None = None
    style: str | None = None  # Vazio: mantém o do corte.
    clip: str | None = None  # Só este corte, mesmo que seja de uma escolha anterior.
    pending: bool = False  # Só prévias desatualizadas, inclusive as que surgirem no caminho.
    approved: bool = False  # Só corte aprovado.


def create(
    db: sqlite3.Connection, project_id: str, order: SelectOrder | RenderOrder | None = None
) -> str:
    select = order if isinstance(order, SelectOrder) else None
    render = order if isinstance(order, RenderOrder) else None
    videos = select.then if select else render
    job_id = uuid.uuid4().hex
    try:
        db.execute(
            """INSERT INTO jobs (id, project_id, status, message, created_at, kind, ai_model,
                   ai_budget_usd, plays, render_json)
               VALUES (?,?,'queued','Na fila',?,?,?,?,?,?)""",
            (job_id, project_id, now(),
             "select" if select else "render" if render else "transcribe",
             select and select.model, select and select.budget_usd,
             bool(select and select.plays),
             videos and json.dumps(asdict(videos))),
        )  # fmt: skip
    except sqlite3.IntegrityError as exc:
        raise _refused(exc) from exc
    return job_id


def _refused(exc: sqlite3.IntegrityError) -> ClipperError:
    if "project_deleted" in str(exc):
        return ClipperError("project_not_found", "Projeto não encontrado.", 404)
    return ClipperError("job_active", "Este projeto já tem uma tarefa em andamento.", 409)


def get(db: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise ClipperError("job_not_found", "Tarefa não encontrada.", 404)
    return row


def active(db: sqlite3.Connection, project_id: str) -> str | None:
    """Tarefa do projeto que está na fila, rodando ou que ficou pela metade."""
    row = db.execute(
        "SELECT id FROM jobs WHERE project_id = ? AND status IN ('queued', 'running')",
        (project_id,),
    ).fetchone()
    return row["id"] if row else None


def recover(db: sqlite3.Connection) -> int:
    """Devolve à fila o que ficou 'running'. Só vale com o worker exclusivo travado."""
    with transaction(db):
        db.execute(
            """UPDATE jobs SET status = 'cancelled', message = 'Cancelada', finished_at = ?
               WHERE status = 'running' AND cancel_requested = 1""",
            (now(),),
        )
        db.execute(
            """UPDATE jobs SET status = 'failed', error_code = 'interrupted', finished_at = ?,
                   message = 'O processamento foi interrompido várias vezes seguidas. '
                          || 'Reinicie o computador e use "retomar".'
               WHERE status = 'running' AND interruptions >= ?""",
            (now(), MAX_INTERRUPTIONS),
        )
        return db.execute(
            """UPDATE jobs SET status = 'queued', interruptions = interruptions + 1,
                   message = 'Retomando após interrupção'
               WHERE status = 'running'"""
        ).rowcount


def claim(db: sqlite3.Connection) -> sqlite3.Row | None:
    row: sqlite3.Row | None = db.execute(
        """UPDATE jobs SET status = 'running', started_at = coalesce(started_at, ?)
           WHERE id = (SELECT id FROM jobs WHERE status = 'queued'
                       ORDER BY created_at, rowid LIMIT 1)
           RETURNING *""",
        (now(),),
    ).fetchone()
    return row


def update(db: sqlite3.Connection, job_id: str, stage: str, progress: float, message: str) -> None:
    db.execute(
        """UPDATE jobs SET stage = ?, progress = ?, message = ?
           WHERE id = ? AND status = 'running'""",
        (stage, min(max(progress, 0.0), 1.0), message, job_id),
    )


def finish(
    db: sqlite3.Connection, job_id: str, status: str, message: str, error_code: str | None = None
) -> None:
    db.execute(
        """UPDATE jobs SET status = ?, message = ?, error_code = ?, finished_at = ?,
               progress = CASE WHEN ? = 'done' THEN 1 ELSE progress END
           WHERE id = ? AND status = 'running'""",
        (status, message, error_code, now(), status, job_id),
    )


def request_cancel(db: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    with transaction(db):
        get(db, job_id)
        db.execute(
            """UPDATE jobs SET status = 'cancelled', message = 'Cancelada', finished_at = ?
               WHERE id = ? AND status = 'queued'""",
            (now(), job_id),
        )
        db.execute(
            """UPDATE jobs SET cancel_requested = 1, message = 'Cancelando'
               WHERE id = ? AND status = 'running'""",
            (job_id,),
        )
        return get(db, job_id)


def retry(db: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    with transaction(db):
        job = get(db, job_id)
        if job["status"] not in ("failed", "cancelled"):
            raise ClipperError(
                "job_not_retryable", "Só dá para retomar tarefa cancelada ou com falha.", 409
            )
        try:
            db.execute(
                """UPDATE jobs SET status = 'queued', message = 'Na fila', error_code = NULL,
                       cancel_requested = 0, interruptions = 0, finished_at = NULL WHERE id = ?""",
                (job_id,),
            )
        except sqlite3.IntegrityError as exc:
            raise _refused(exc) from exc
        return get(db, job_id)
