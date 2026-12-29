"""Cronograma: quando o usuário pretende postar cada corte. É um lembrete; nada aqui envia."""

import sqlite3
from datetime import UTC, datetime
from typing import Any

from app.core.errors import ClipperError
from app.db import review
from app.db.database import now, transaction
from app.publishing import marks

Row = dict[str, Any]


def planned(db: sqlite3.Connection, clip_id: str, platform: str) -> str | None:
    row = db.execute(
        "SELECT planned_at FROM post_plans WHERE clip_id = ? AND platform = ?", (clip_id, platform)
    ).fetchone()
    return row["planned_at"] if row else None


def save(db: sqlite3.Connection, items: list[Row]) -> None:
    """Tudo ou nada. Sem data, tira do cronograma."""
    with transaction(db):
        for item in items:
            clip = review.get(db, item["clip_id"])
            if item["planned_at"] is None:
                db.execute(
                    "DELETE FROM post_plans WHERE clip_id = ? AND platform = ?",
                    (item["clip_id"], item["platform"]),
                )
                continue
            when = _when(item["planned_at"])
            problem = marks.final(db, clip)[1]
            if problem:
                raise ClipperError("not_approved", problem, 409)
            db.execute(
                """INSERT INTO post_plans VALUES (?, ?, ?)
                   ON CONFLICT (clip_id, platform)
                   DO UPDATE SET planned_at = excluded.planned_at""",
                (item["clip_id"], item["platform"], when),
            )


def _when(value: str) -> str:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise ClipperError("bad_schedule", "Informe o dia e a hora.", 422)
    if moment < datetime.now(UTC):
        raise ClipperError("bad_schedule", "Escolha um dia e uma hora que ainda não passaram.", 422)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def view(db: sqlite3.Connection) -> Row:
    """O que está planejado, inclusive o que perdeu a aprovação, e o que falta planejar."""
    rows = db.execute(
        """SELECT c.id AS clip_id, c.title, c.position, p.name AS project_name, n.platform,
               planned_at
           FROM (SELECT clip_id, platform, planned_at FROM post_plans
                 UNION ALL  -- Agendado direto no YouTube, sem passar pelo cronograma.
                 SELECT clip_id, platform, min(publish_at) FROM publications
                 WHERE publish_at IS NOT NULL
                     AND status NOT IN ('failed', 'cancelled', 'removed')
                     AND NOT EXISTS (SELECT 1 FROM post_plans o
                                     WHERE o.clip_id = publications.clip_id
                                         AND o.platform = publications.platform)
                 GROUP BY clip_id, platform) n
           JOIN clips c ON c.id = n.clip_id JOIN selections s ON s.id = c.selection_id
           JOIN projects p ON p.id = s.project_id
           WHERE p.deleted_at IS NULL"""
    ).fetchall()
    items = [dict(row) | _state(db, row["clip_id"], row["platform"]) for row in rows]
    for item in items:  # Quem manda no dia é o YouTube, quando ele já tem a data.
        item["planned_at"] = item.pop("publish_at") or item["planned_at"]
    taken = {(item["clip_id"], item["platform"]) for item in items}
    free = [
        {"clip_id": clip["id"], "platform": platform, "title": clip["title"],
         "project_name": clip["project_name"]}
        for clip in sorted(review.ready(db), key=lambda c: (c["project_name"], c["position"]))
        for platform in marks.TABLES
        if (clip["id"], platform) not in taken
        and _state(db, clip["id"], platform)["state"] == "planned"
    ]  # fmt: skip
    return {"items": sorted(items, key=lambda i: i["planned_at"]), "free": free}


def _state(db: sqlite3.Connection, clip_id: str, platform: str) -> Row:
    final, problem = marks.final(db, review.get(db, clip_id))
    sent = db.execute(
        """SELECT status, publish_at, remote_privacy FROM publications
           WHERE platform = ? AND status NOT IN ('failed', 'cancelled', 'removed')
               AND (final_sha256 = ? OR (? IS NULL AND clip_id = ?))
           ORDER BY created_at DESC LIMIT 1""",
        (platform, final, final, clip_id),
    ).fetchone()
    if sent:
        waits = bool(sent["publish_at"]) and sent["remote_privacy"] == "private"
        if sent["status"] != "sent" or (waits and sent["publish_at"] <= now()):
            state = "check"
        else:
            state = "scheduled" if waits else "posted"
        return {"state": state, "publish_at": sent["publish_at"], "problem": ""}
    if marks.seen(db, platform, clip_id, final)["marked_at"]:
        return {"state": "posted", "publish_at": None, "problem": ""}
    return {"state": "blocked" if problem else "planned", "publish_at": None, "problem": problem}
