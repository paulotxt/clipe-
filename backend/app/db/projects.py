import sqlite3
import uuid
from dataclasses import dataclass

from app.core.errors import ClipperError
from app.db import jobs
from app.db.database import now, transaction

RIGHTS_TEXT = {
    "own": "Declaro que este vídeo é meu e que posso editá-lo e publicá-lo.",
    "authorized": "Declaro que tenho autorização do titular para editar e publicar este vídeo.",
}


@dataclass(frozen=True)
class NewProject:
    name: str
    source_kind: str
    source_ref: str
    rights_basis: str
    rights_note: str
    language: str | None


def create(
    db: sqlite3.Connection, new: NewProject, select: jobs.SelectOrder | None = None
) -> tuple[str, str]:
    """Cria o projeto com a declaração de direitos e já coloca o processamento na fila."""
    if new.rights_basis not in RIGHTS_TEXT:
        raise ClipperError("rights_required", "Declare se o vídeo é seu ou se foi autorizado.", 422)
    if new.rights_basis == "authorized" and not new.rights_note.strip():
        raise ClipperError(
            "rights_note_required",
            "Diga quem autorizou o uso e onde está o registro (contrato, e-mail, licença).",
            422,
        )
    project_id = uuid.uuid4().hex
    with transaction(db):
        db.execute(
            """INSERT INTO projects (id, name, source_kind, source_ref, language, rights_basis,
                   rights_note, rights_text, rights_declared_at, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (project_id, new.name, new.source_kind, new.source_ref, new.language,
             new.rights_basis, new.rights_note.strip(), RIGHTS_TEXT[new.rights_basis],
             now(), now()),
        )  # fmt: skip
        job_id = jobs.create(db, project_id, select)
    return project_id, job_id


def get(db: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute(
        "SELECT * FROM projects WHERE id = ? AND deleted_at IS NULL", (project_id,)
    ).fetchone()
    if row is None:
        raise ClipperError("project_not_found", "Projeto não encontrado.", 404)
    return row
