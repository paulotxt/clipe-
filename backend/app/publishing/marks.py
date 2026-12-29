"""O "já postei" de cada rede: anotação do usuário sobre um vídeo exato. Nada aqui envia."""

import sqlite3
from pathlib import Path
from typing import Any

from app.core.errors import ClipperError
from app.db import review
from app.db.database import now, transaction

Row = dict[str, Any]
TABLES = {"youtube": "youtube_marks", "tiktok": "tiktok_marks"}


def final(db: sqlite3.Connection, clip: Row) -> tuple[str | None, str]:
    """O vídeo final aprovado, ou por que ainda não dá para postar."""
    approved = review.approval(db, clip)
    if approved is None or not approved["final_path"]:
        return None, "Aprove o corte e gere o vídeo final antes de postar."
    if not Path(approved["final_path"]).is_file():
        return None, "O vídeo final sumiu da pasta. Gere de novo antes de postar."
    return approved["final_sha256"], ""


def seen(db: sqlite3.Connection, platform: str, clip_id: str, final_sha256: str | None) -> Row:
    # O mesmo vídeo pode existir em outro projeto: a anotação vale para o vídeo.
    marks = db.execute(
        f"""SELECT * FROM {TABLES[platform]} WHERE clip_id = ? OR final_sha256 = ?
            ORDER BY marked_at DESC""",  # noqa: S608
        (clip_id, final_sha256),
    ).fetchall()
    this = next((m["marked_at"] for m in marks if m["final_sha256"] == final_sha256), None)
    older = {k: marks[0][k] for k in ("final_sha256", "marked_at")} if marks and not this else None
    return {"marked_at": this, "older": older}


def mark(db: sqlite3.Connection, platform: str, clip_id: str, final_sha256: str) -> None:
    """Vale para o vídeo que a tela mostrou."""
    with transaction(db):
        current, problem = final(db, review.get(db, clip_id))
        if problem:
            raise ClipperError("not_approved", problem, 409)
        if current != final_sha256:
            raise ClipperError(
                "clip_changed", "O corte mudou depois que você abriu. Confira de novo.", 409
            )
        db.execute(
            f"INSERT OR IGNORE INTO {TABLES[platform]} VALUES (?, ?, ?)",  # noqa: S608
            (final_sha256, clip_id, now()),
        )


def unmark(db: sqlite3.Connection, platform: str, clip_id: str, final_sha256: str) -> None:
    """Corrige um engano, inclusive em versão antiga. Por isso não pede aprovação."""
    review.get(db, clip_id)
    db.execute(f"DELETE FROM {TABLES[platform]} WHERE final_sha256 = ?", (final_sha256,))  # noqa: S608
