import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.errors import ClipperError
from app.db import jobs, projects, versions
from app.db.database import connect, now, transaction
from app.editing import captions

MODELS = ("opus", "sonnet", "haiku")


def order(
    settings: Settings, model: str | None, budget_usd: float | None, plays: bool = False
) -> jobs.SelectOrder:
    model = model or settings.ai_model
    budget = settings.ai_budget_usd if budget_usd is None else budget_usd
    if model not in MODELS:
        raise ClipperError("unknown_model", "Escolha o modelo: opus, sonnet ou haiku.", 422)
    if not 0 < budget <= 50:
        raise ClipperError("invalid_budget", "O teto precisa ficar entre 0 e 50 dólares.", 422)
    return jobs.SelectOrder(model, budget, plays)


def request(db: sqlite3.Connection, project_id: str, wanted: jobs.SelectOrder) -> str:
    projects.get(db, project_id)
    return jobs.create(db, project_id, wanted)


class JobLedger:
    """Gasto da tarefa com IA, somando quedas e retomadas."""

    def __init__(self, db_path: Path, job_id: str, model: str, budget_usd: float) -> None:
        self._path = db_path
        self._job = job_id
        self._model = model
        self._budget = budget_usd

    def left(self) -> float:
        with connect(self._path) as db:
            return self._budget - spent(db, self._job)

    def open(self, purpose: str, estimate: float) -> int:
        with connect(self._path) as db:
            row = db.execute(
                """INSERT INTO ai_calls (job_id, purpose, model, status, cost_usd, created_at)
                   VALUES (?,?,?,'started',?,?) RETURNING id""",
                (self._job, purpose, self._model, estimate, now()),
            ).fetchone()
        return int(row["id"])

    def close(self, call: int, cost: float, ok: bool) -> None:
        with connect(self._path) as db:
            db.execute(
                "UPDATE ai_calls SET status = ?, cost_usd = ? WHERE id = ?",
                ("ok" if ok else "failed", cost, call),
            )


def spent(db: sqlite3.Connection, job_id: str) -> float:
    row = db.execute("SELECT total(cost_usd) FROM ai_calls WHERE job_id = ?", (job_id,)).fetchone()
    return float(row[0])


def save(
    db: sqlite3.Connection,
    job: sqlite3.Row,
    transcript_key: str,
    note: str,
    rejected: list[dict[str, Any]],
    clips: list[dict[str, Any]],
) -> None:
    """Grava tudo ou nada. Refazer a mesma tarefa após uma queda não duplica."""
    with transaction(db):
        if db.execute("SELECT 1 FROM selections WHERE job_id = ?", (job["id"],)).fetchone():
            return
        # Escolher de novo mantém a legenda do projeto; o padrão só vale para projeto novo.
        before = db.execute(
            """SELECT c.style FROM clips c JOIN selections s ON s.id = c.selection_id
               WHERE s.project_id = ?
               ORDER BY s.created_at DESC, s.rowid DESC, c.position LIMIT 1""",
            (job["project_id"],),
        ).fetchone()
        style = before["style"] if before else captions.DEFAULT
        selection_id = uuid.uuid4().hex
        db.execute(
            """INSERT INTO selections (id, project_id, job_id, transcript_key, model, note,
                   rejected_json, created_at) VALUES (?,?,?,?,?,?,?,?)""",
            (selection_id, job["project_id"], job["id"], transcript_key, job["ai_model"], note,
             json.dumps(rejected, ensure_ascii=False), now()),
        )  # fmt: skip
        for position, clip in enumerate(clips, 1):
            # O vídeo começa só com a legenda (D74). A frase na tela é escrita na revisão.
            said = clip["texts"] and clip["texts"] | {"hook": ""}
            db.execute(
                """INSERT INTO clips (id, selection_id, position, start_s, end_s, kind, title, hook,
                       reason, risks, scores_json, text, texts_json, style)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (uuid.uuid4().hex, selection_id, position, clip["start"], clip["end"],
                 clip["kind"], clip["title"], "", clip["reason"], clip["risks"],
                 json.dumps(clip["scores"]), clip["text"],
                 json.dumps(said, ensure_ascii=False) if said else None, style),
            )  # fmt: skip


def latest(db: sqlite3.Connection, project_id: str) -> dict[str, Any]:
    projects.get(db, project_id)
    row = db.execute(
        """SELECT * FROM selections WHERE project_id = ?
           ORDER BY created_at DESC, rowid DESC LIMIT 1""",
        (project_id,),
    ).fetchone()
    if row is None:
        raise ClipperError("selection_not_ready", "Os cortes ainda não foram escolhidos.", 404)
    clips = db.execute(
        "SELECT * FROM clips WHERE selection_id = ? ORDER BY position", (row["id"],)
    ).fetchall()
    return {
        "id": row["id"],
        "model": row["model"],
        "note": row["note"],
        "created_at": row["created_at"],
        "cost_usd_estimate": round(spent(db, row["job_id"]), 4),
        "scores_are_estimates": True,
        "rejected": json.loads(row["rejected_json"]),
        "clips": [
            {
                "id": clip["id"],
                "position": clip["position"],
                "start": clip["start_s"],
                "end": clip["end_s"],
                "kind": clip["kind"],
                "title": clip["title"],
                "hook": clip["hook"],
                "reason": clip["reason"],
                "risks": clip["risks"],
                "scores": json.loads(clip["scores_json"]),
                "text": clip["text"],
                "texts": json.loads(clip["texts_json"] or "null"),
                "version": _version(db, clip["id"]),
            }
            for clip in clips
        ],
    }


def _version(db: sqlite3.Connection, clip_id: str) -> dict[str, Any] | None:
    row = versions.latest(db, clip_id)
    if row is None:
        return None
    return {
        "id": row["id"],
        "number": row["number"],
        "plan": json.loads(row["plan_json"]),
        "preview_path": row["preview_path"],
        "final_path": row["final_path"],
    }
