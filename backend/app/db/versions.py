"""Versões de cada corte: plano de edição e os vídeos gerados a partir dele."""

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from app.core.errors import ClipperError
from app.db.database import now, transaction
from app.editing.plan import digest


def latest(db: sqlite3.Connection, clip_id: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = db.execute(
        "SELECT * FROM clip_versions WHERE clip_id = ? ORDER BY number DESC LIMIT 1", (clip_id,)
    ).fetchone()
    return row


def watchable(db: sqlite3.Connection, clip_id: str) -> sqlite3.Row | None:
    """A mais nova com prévia: enquanto a seguinte é gerada, a tela segue mostrando esta."""
    row: sqlite3.Row | None = db.execute(
        """SELECT * FROM clip_versions WHERE clip_id = ? AND preview_path IS NOT NULL
           ORDER BY number DESC LIMIT 1""",
        (clip_id,),
    ).fetchone()
    return row


def add(db: sqlite3.Connection, clip_id: str, plan: dict[str, Any], clip_rev: int) -> sqlite3.Row:
    """Plano igual ao da última versão não cria outra. `clip_rev`: revisão que gerou o plano."""
    with transaction(db):
        last = latest(db, clip_id)
        if last and last["plan_sha256"] == digest(plan):
            db.execute("UPDATE clip_versions SET clip_rev = ? WHERE id = ?", (clip_rev, last["id"]))
            return last
        db.execute(
            """INSERT INTO clip_versions
                   (id, clip_id, number, plan_json, plan_sha256, source_sha256, created_at,
                    clip_rev) VALUES (?,?,?,?,?,?,?,?)""",
            (uuid.uuid4().hex, clip_id, last["number"] + 1 if last else 1, json.dumps(plan),
             digest(plan), plan["source_sha256"], now(), clip_rev),
        )  # fmt: skip
        created = latest(db, clip_id)
        assert created is not None  # noqa: S101
        return created


def set_file(
    db: sqlite3.Connection,
    version_id: str,
    quality: str,
    path: Path,
    sha256: str,
    warnings: list[str],
) -> None:
    sql = {
        "preview": "UPDATE clip_versions SET preview_path = ?, preview_sha256 = ?, "
        "warnings_json = ? WHERE id = ?",
        "final": "UPDATE clip_versions SET final_path = ?, final_sha256 = ?, "
        "warnings_json = ? WHERE id = ?",
    }
    db.execute(
        sql[quality], (str(path), sha256, json.dumps(warnings, ensure_ascii=False), version_id)
    )


def clips_to_render(
    db: sqlite3.Connection, project_id: str, position: int | None
) -> list[sqlite3.Row]:
    """Cortes da última seleção do projeto, ou só um deles."""
    rows = db.execute(
        """SELECT * FROM clips WHERE selection_id =
               (SELECT id FROM selections WHERE project_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT 1)
           ORDER BY position""",
        (project_id,),
    ).fetchall()
    if not rows:
        raise ClipperError("no_clips", "Este projeto ainda não tem cortes escolhidos.", 409)
    if position is not None:
        rows = [row for row in rows if row["position"] == position]
        if not rows:
            raise ClipperError("clip_not_found", f"O corte {position} não existe.", 404)
    return rows
