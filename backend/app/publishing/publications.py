"""Publicações: a confirmação do usuário e o que aconteceu com cada envio."""

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.errors import ClipperError
from app.core.files import sha256
from app.db import review
from app.db.database import now, transaction
from app.editing import content
from app.publishing import accounts, marks, schedule

Row = dict[str, Any]
LIVE = ("pending", "sending")
EARLIEST = timedelta(minutes=15)  # O envio precisa terminar antes da hora marcada.


def _texts(clip: Row) -> tuple[str, str]:
    return content.posts(clip)["youtube"]["title"], content.youtube_description(clip)


def _text_problem(title: str, description: str) -> str:
    if not title.strip():
        return "O título está vazio."
    if len(title) > 100:
        return "O título passa de 100 letras."
    if len(description.encode()) > 5000:
        return "A descrição com as hashtags passa do limite do YouTube."
    if set("<>") & set(title + description):
        return "O YouTube não aceita os sinais < e >. Tire do título e da descrição."
    return ""


def draft(settings: Settings, db: sqlite3.Connection, clip_id: str) -> Row:
    """O que a tela de confirmação mostra. `problem` diz por que ainda não dá para enviar."""
    clip = review.get(db, clip_id)
    approved, account = review.approval(db, clip), accounts.get(db)
    title, description = _texts(clip)
    final, problem = marks.final(db, clip)
    return {
        "clip_id": clip_id,
        "problem": problem or _text_problem(title, description),
        # Sem conexão, o usuário posta à mão com os mesmos textos.
        "connected": accounts.view(settings, db)["state"] == "connected",
        "planned_at": schedule.planned(db, clip_id, "youtube"),
        **marks.seen(db, "youtube", clip_id, final),
        "already_sent": bool(
            approved
            and account
            and _taken(db, account["channel_id"], approved["final_sha256"] or "")
        ),
        "version_id": approved["version_id"] if approved else None,
        "final_sha256": approved["final_sha256"] if approved else None,
        "texts_sha256": content.posts_sha256(clip),
        "title": title,
        "description": description,
        "channel": account and {k: account[k] for k in ("channel_id", "title", "handle")},
    }


def create(settings: Settings, db: sqlite3.Connection, clip_id: str, order: Row) -> Row:
    """Grava a confirmação. Recusa se algo difere do que a tela mostrou."""
    again = _find(db, "request_id = ?", order["request_id"])
    if again:
        if again["clip_id"] != clip_id:
            raise ClipperError("bad_request_id", "Pedido repetido de outro corte.", 409)
        return view(again)
    shown = draft(settings, db, clip_id)
    clip = review.get(db, clip_id)
    approved = review.approval(db, clip)
    if approved is None or not approved["final_path"]:
        raise ClipperError("not_approved", shown["problem"], 409)
    if shown["problem"]:
        raise ClipperError("cannot_publish", shown["problem"], 409)
    if not shown["connected"]:
        raise ClipperError("cannot_publish", "Conecte o YouTube em Contas.", 409)
    if any(order[k] != shown[k] for k in ("version_id", "final_sha256", "texts_sha256")) or (
        order["channel_id"] != shown["channel"]["channel_id"]
    ):
        raise ClipperError(
            "clip_changed", "O corte ou o canal mudou depois que você abriu. Confira de novo.", 409
        )
    when = _when(order["publish_at"], order["privacy"])
    path = Path(approved["final_path"])
    if sha256(path) != approved["final_sha256"]:
        raise ClipperError(
            "final_changed", "O vídeo final sumiu ou mudou. Gere de novo antes de publicar.", 409
        )
    values = {
        "id": uuid.uuid4().hex, "request_id": order["request_id"], "platform": "youtube",
        "clip_id": clip_id, "version_id": approved["version_id"], "approval_id": approved["id"],
        "channel_id": shown["channel"]["channel_id"], "channel_title": shown["channel"]["title"],
        "final_path": str(path), "final_sha256": approved["final_sha256"],
        "texts_sha256": shown["texts_sha256"], "title": shown["title"],
        "description": shown["description"], "privacy": order["privacy"], "publish_at": when,
        "made_for_kids": order["made_for_kids"], "synthetic": order["synthetic"],
        "paid_promotion": order["paid_promotion"], "created_at": now(), "status": "pending",
        "message": "Na fila de envio", "total_bytes": path.stat().st_size,
    }  # fmt: skip
    names = ", ".join(values)
    marks = ", ".join(f":{name}" for name in values)
    try:
        with transaction(db):
            if accounts.get(db) is None:  # Desconectou enquanto o arquivo era conferido.
                raise ClipperError("not_connected", "Conecte o YouTube em Contas.", 409)
            db.execute(f"INSERT INTO publications ({names}) VALUES ({marks})", values)  # noqa: S608
    except sqlite3.IntegrityError as exc:
        if "not_approved" in str(exc):
            raise ClipperError("not_approved", "Aprove o corte antes de publicar.", 409) from exc
        return view(_same(db, values))
    return view(get(db, values["id"]))


def _taken(db: sqlite3.Connection, channel_id: str, final_sha256: str) -> sqlite3.Row | None:
    return _find(
        db,
        """platform = 'youtube' AND channel_id = ? AND final_sha256 = ?
           AND status NOT IN ('failed', 'cancelled', 'removed')""",
        channel_id,
        final_sha256,
    )


def _same(db: sqlite3.Connection, values: Row) -> sqlite3.Row:
    """Clique duplo: devolve o envio que já existe, se for o mesmo pedido e ainda não saiu."""
    found = _find(db, "request_id = ?", values["request_id"]) or _taken(
        db, values["channel_id"], values["final_sha256"]
    )
    same = ("clip_id", "texts_sha256", "privacy", "publish_at", "made_for_kids", "synthetic",
            "paid_promotion")  # fmt: skip
    if found and found["status"] in LIVE and all(found[k] == values[k] for k in same):
        return found
    raise ClipperError(
        "already_sent",
        "Este vídeo já foi enviado a este canal. Para mudar algo nele, use o YouTube Studio.",
        409,
    )


def _when(value: str | None, privacy: str) -> str | None:
    if value is None:
        return None
    if privacy != "private":
        raise ClipperError("bad_schedule", "O agendamento só vale com o vídeo privado.", 422)
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        raise ClipperError("bad_schedule", "Informe a data e a hora do agendamento.", 422)
    if moment < datetime.now(UTC) + EARLIEST:
        raise ClipperError(
            "bad_schedule", "Agende para daqui a 15 minutos ou mais: o envio leva um tempo.", 422
        )
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find(db: sqlite3.Connection, where: str, *args: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = db.execute(
        f"SELECT * FROM publications WHERE {where}",  # noqa: S608
        args,
    ).fetchone()
    return row


def get(db: sqlite3.Connection, publication_id: str) -> sqlite3.Row:
    row = _find(db, "id = ?", publication_id)
    if row is None:
        raise ClipperError("publication_not_found", "Envio não encontrado.", 404)
    return row


def history(db: sqlite3.Connection) -> list[Row]:
    rows = db.execute("SELECT * FROM publications ORDER BY created_at DESC, rowid DESC")
    return [view(row) for row in rows]


def view(row: sqlite3.Row) -> Row:
    keys = ("id", "clip_id", "platform", "channel_title", "title", "privacy", "publish_at",
            "created_at", "status", "message", "error_code", "remote_privacy", "finished_at",
            "final_sha256", "video_id")  # fmt: skip
    done = row["sent_bytes"] / row["total_bytes"] if row["total_bytes"] else 0
    link = f"https://youtu.be/{row['video_id']}" if row["video_id"] else None
    return {k: row[k] for k in keys} | {
        "progress": round(done, 3),
        "cancel_requested": bool(row["cancel_requested"]),
        "url": link,
    }


def update(db: sqlite3.Connection, publication_id: str, **values: Any) -> None:
    names = ", ".join(f"{name} = :{name}" for name in values)
    db.execute(
        f"UPDATE publications SET {names} WHERE id = :_id",  # noqa: S608
        values | {"_id": publication_id},
    )


def cancel(db: sqlite3.Connection, publication_id: str) -> Row:
    with transaction(db):
        row = get(db, publication_id)
        if row["status"] == "pending":
            update(db, publication_id, status="cancelled", finished_at=now(),
                   message="Cancelado. Nada foi enviado.")  # fmt: skip
        elif row["status"] == "sending":
            update(db, publication_id, cancel_requested=1)
        else:
            raise ClipperError("not_cancellable", "Este envio já terminou.", 409)
    return view(get(db, publication_id))


def release(db: sqlite3.Connection, publication_id: str) -> Row:
    """O usuário olhou no YouTube Studio e o vídeo não está lá. Só ele pode afirmar isso."""
    with transaction(db):
        if get(db, publication_id)["status"] != "uncertain":
            raise ClipperError("not_uncertain", "Este envio não está em dúvida.", 409)
        update(db, publication_id, status="failed", finished_at=now(), next_check_at=None,
               message="Você confirmou que o vídeo não chegou ao YouTube.")  # fmt: skip
    return view(get(db, publication_id))


def check_now(db: sqlite3.Connection, publication_id: str) -> Row:
    """Pede ao worker para consultar o YouTube outra vez."""
    row = get(db, publication_id)
    if row["status"] not in ("processing", "sent", "uncertain"):
        raise ClipperError("nothing_to_check", "Não há o que conferir neste envio.", 409)
    if not accounts.connected_to(db, row["channel_id"]):
        raise ClipperError(
            "other_channel", f"Conecte o canal {row['channel_title']} em Contas para conferir.", 409
        )
    update(db, publication_id, next_check_at=now())
    return view(get(db, publication_id))
