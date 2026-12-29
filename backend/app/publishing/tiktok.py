"""TikTok à mão: o que a tela mostra para o usuário postar. Nada aqui fala com o TikTok."""

import re
import sqlite3
from typing import Any

from app.db import review
from app.editing import content
from app.publishing import marks, schedule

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
    text = content.tiktok_text(clip)
    final, problem = marks.final(db, clip)
    return {
        "clip_id": clip_id,
        "problem": problem,
        "final_sha256": final,
        "text": text,
        "warnings": text_warnings(text),
        "planned_at": schedule.planned(db, clip_id, "tiktok"),
        **marks.seen(db, "tiktok", clip_id, final),
    }
