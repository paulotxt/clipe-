"""TikTok à mão: o que a tela mostra para o usuário postar. Nada aqui fala com o TikTok."""

import re
import sqlite3
from pathlib import Path
from typing import Any

from app.core.errors import ClipperError
from app.db import review
from app.db.database import now, transaction
from app.editing import content

Row = dict[str, Any]
# Limite escrito na documentação da API (docs/API-LIMITS.md). Na tela do TikTok pode ser outro.
MAX_TEXT = 2200
MAX_TAGS = 5  # Relatado pela imprensa; o TikTok não documenta. Por isso só avisa.


def text_warnings(text: str) -> list[str]:
    found = []
    size = len(text.encode("utf-16-le")) // 2  # Como o TikTok conta: um emoji vale 2 ou mais.
    if size > MAX_TEXT:
        found.append(
            f"O texto tem {size} caracteres na conta do TikTok, que documenta até {MAX_TEXT}. "
            "Ele pode recusar ou cortar o fim. Encurte na revisão."
        )
    tags = len(re.findall(r"#\w", text))
    if tags > MAX_TAGS:
        found.append(
            f"São {tags} hashtags. Há relatos de que o TikTok só aceita {MAX_TAGS} por postagem. "
            "Se ele reclamar, tire algumas."
        )
    return found


def draft(db: sqlite3.Connection, clip_id: str) -> Row:
    """`problem` diz por que ainda não dá para postar."""
    clip = review.get(db, clip_id)
    approved, text = review.approval(db, clip), content.tiktok_text(clip)
    problem = ""
    if approved is None or not approved["final_path"]:
        problem = "Aprove o corte e gere o vídeo final antes de postar."
    elif not Path(approved["final_path"]).is_file():
        problem = "O vídeo final sumiu da pasta. Gere de novo antes de postar."
    final = approved["final_sha256"] if approved and not problem else None
    # O mesmo vídeo pode existir em outro projeto: a anotação vale para o vídeo.
    marks = db.execute(
        """SELECT * FROM tiktok_marks WHERE clip_id = ? OR final_sha256 = ?
           ORDER BY marked_at DESC""",
        (clip_id, final),
    ).fetchall()
    this = next((m["marked_at"] for m in marks if m["final_sha256"] == final), None)
    older = {k: marks[0][k] for k in ("final_sha256", "marked_at")} if marks and not this else None
    return {
        "clip_id": clip_id,
        "problem": problem,
        "final_sha256": final,
        "text": text,
        "warnings": text_warnings(text),
        "marked_at": this,
        "older": older,
    }


def mark(db: sqlite3.Connection, clip_id: str, final_sha256: str) -> Row:
    """Vale para o vídeo que a tela mostrou."""
    with transaction(db):
        shown = draft(db, clip_id)
        if shown["problem"]:
            raise ClipperError("not_approved", shown["problem"], 409)
        if shown["final_sha256"] != final_sha256:
            raise ClipperError(
                "clip_changed", "O corte mudou depois que você abriu. Confira de novo.", 409
            )
        db.execute(
            "INSERT OR IGNORE INTO tiktok_marks VALUES (?, ?, ?)", (final_sha256, clip_id, now())
        )
    return draft(db, clip_id)


def unmark(db: sqlite3.Connection, clip_id: str, final_sha256: str) -> Row:
    """Corrige um engano, inclusive em versão antiga. Por isso não pede aprovação."""
    review.get(db, clip_id)
    db.execute("DELETE FROM tiktok_marks WHERE final_sha256 = ?", (final_sha256,))
    return draft(db, clip_id)
