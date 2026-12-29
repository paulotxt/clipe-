"""Envio ao YouTube, em partes e retomável. Um por vez, em uma thread do worker.

Regra central: depois que a última parte sai, o vídeo pode existir lá mesmo sem resposta.
Nesse caso o Clipper só pergunta; nunca manda de novo sozinho.
"""

import json
import logging
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.errors import ClipperError
from app.core.files import sha256
from app.core.secrets import protect, unprotect
from app.db import review
from app.db.database import connect, now
from app.publishing import accounts, google, publications
from app.publishing.google import Offline, Reply

log = logging.getLogger("clipper.worker")
MAX_FAILURES = 9  # Seguidas. Com a espera dobrando até 1 minuto, dá uns 5 minutos.
CHANNEL_DAYS = 7
Sleep = Callable[[float], None]


class Stop(Exception):
    """O envio não pode seguir, e com certeza não há vídeo no YouTube."""

    def __init__(self, status: str, code: str, message: str) -> None:
        super().__init__(code)
        self.status, self.code, self.message = status, code, message


class Doubt(Exception):
    """A última parte saiu e não dá para saber se o vídeo ficou lá."""


def loop(settings: Settings) -> None:
    while True:
        try:
            busy = run_once(settings)
        except Exception as exc:  # Um erro aqui não pode desligar os próximos envios.
            log.error("falha na publicação: %s", type(exc).__name__)
            busy = False
        if not busy:
            time.sleep(2)


def run_once(settings: Settings, sleep: Sleep = time.sleep) -> bool:
    """Retoma, envia ou confere uma publicação. False se não há nada a fazer agora."""
    with connect(settings.db_path) as db:
        row = db.execute(
            """SELECT * FROM publications WHERE status IN ('sending', 'pending')
               ORDER BY status = 'pending', created_at, rowid LIMIT 1"""
        ).fetchone()
        if row:
            _Sender(settings, db, row, sleep).run()
            return True
        row = db.execute(
            """SELECT * FROM publications WHERE next_check_at <= ?
                   AND status IN ('processing', 'sent', 'uncertain')
               ORDER BY next_check_at LIMIT 1""",
            (now(),),
        ).fetchone()
        if row:
            _check(settings, db, row)
            return True
        _keep_channel_fresh(settings, db)
    return False


class _Sender:
    def __init__(
        self, settings: Settings, db: sqlite3.Connection, row: sqlite3.Row, sleep: Sleep
    ) -> None:
        self.settings, self.db, self.row, self.sleep = settings, db, row, sleep
        self.id: str = row["id"]
        self.path = Path(row["final_path"])
        self.size: int = row["total_bytes"]
        self.last_sent = bool(row["last_part_sent"])
        self.failures = 0
        self.furthest = 0

    def run(self) -> None:
        try:
            try:
                video = self._send()
            except (Stop, Doubt):
                raise
            except Exception as exc:  # Não repete sozinho o que não entende.
                log.error("publicação %s: falha inesperada (%s)", self.id, type(exc).__name__)
                if self.last_sent:
                    raise Doubt from None
                raise Stop("failed", "unexpected", "Algo inesperado falhou. Nada foi publicado."
                           ) from None  # fmt: skip
        except Stop as stop:
            log.warning("publicação %s parou: %s", self.id, stop.code)
            self._save(status=stop.status, error_code=stop.code, message=stop.message,
                       finished_at=now(), session=None)  # fmt: skip
        except Doubt:
            log.warning("publicação %s ficou incerta", self.id)
            self._save(
                status="uncertain", error_code="uncertain", next_check_at=_after(60), checks=0,
                message="A conexão caiu no fim do envio. O vídeo pode já estar no YouTube. "
                        "Não envie de novo antes de conferir.",
            )  # fmt: skip
        else:
            status = video.get("status") or {}
            self._save(status="processing", video_id=video["id"], sent_bytes=self.size,
                       remote_privacy=status.get("privacyStatus"), session=None, checks=0,
                       next_check_at=_after(5), message="O YouTube recebeu e está processando",
                       error_code=None)  # fmt: skip
            log.info("publicação %s recebida pelo YouTube", self.id)

    def _save(self, **values: Any) -> None:
        publications.update(self.db, self.id, **values)

    def _send(self) -> dict[str, Any]:
        url: str | None = None
        if self.row["status"] == "pending":
            self._guard()
            self._begin()
        elif self.row["session"]:
            url = unprotect(self.row["session"])
            if url is None and self.last_sent:
                raise Doubt
        if self.last_sent or url:
            reply = self._ask(url)
        else:
            reply = None
        if reply and reply.status in (200, 201):  # Já está lá, seja o que for do arquivo daqui.
            return self._video(reply)
        self._same_file()
        while True:
            if reply is None:  # Sessão nova: nenhum vídeo existe ainda.
                self._guard()
                url, offset = self._open_session(), 0
            elif reply.status in (200, 201):
                return self._video(reply)
            else:
                offset = _received(reply)
                self._save(last_part_sent=0)  # Incompleto: não há vídeo.
                self.last_sent = False
            assert url is not None  # noqa: S101
            if offset > self.furthest:  # Conexão ruim, mas andando: não desistir.
                self.furthest, self.failures = offset, 0
            self._save(sent_bytes=offset)
            self._guard()
            reply = self._part(url, offset)

    def _begin(self) -> None:
        try:
            changed = self.db.execute(
                """UPDATE publications SET status = 'sending', message = 'Enviando ao YouTube'
                   WHERE id = ? AND status = 'pending'""",
                (self.id,),
            ).rowcount
        except sqlite3.IntegrityError:
            raise _not_approved() from None
        if not changed:  # Cancelado neste instante.
            raise Stop("cancelled", "cancelled", "Cancelado. Nada foi enviado.")

    def _guard(self) -> None:
        """Antes de cada parte: ainda pode sair? A última parte é a que cria o vídeo."""
        row = publications.get(self.db, self.id)
        if row["cancel_requested"]:
            raise Stop("cancelled", "cancelled", "Cancelado. Nada foi publicado.")
        if row["status"] == "cancelled":
            raise Stop("cancelled", row["error_code"] or "cancelled", row["message"])
        approved = review.approval(self.db, review.get(self.db, row["clip_id"]))
        if (
            approved is None
            or approved["id"] != row["approval_id"]
            or approved["final_sha256"] != row["final_sha256"]
        ):
            raise _not_approved()
        account = accounts.get(self.db)
        if account is None or account["channel_id"] != row["channel_id"]:
            raise Stop("failed", "channel_changed",
                       "O canal conectado não é mais o que você confirmou. Nada foi publicado.",
                       )  # fmt: skip
        if row["publish_at"]:
            left = datetime.fromisoformat(row["publish_at"]) - datetime.now(UTC)
            if left < timedelta(minutes=2):  # Com a hora vencida, o YouTube publicaria já.
                raise Stop("failed", "late", "O horário marcado passou antes de o envio terminar. "
                           "Nada foi publicado.")  # fmt: skip

    def _same_file(self) -> None:
        if sha256(self.path) != self.row["final_sha256"]:
            raise Stop("failed", "final_changed",
                       "O vídeo final sumiu ou mudou. Gere de novo e publique.")  # fmt: skip

    def _token(self, renew: bool = False) -> dict[str, str]:
        try:
            return {"Authorization": f"Bearer {accounts.access(self.settings, self.db, renew)}"}
        except ClipperError as exc:
            if self.last_sent:
                raise Doubt from None
            raise Stop("failed", exc.code, exc.message) from None

    def _wait(self, reply: Reply | None = None) -> None:
        """Espera antes de tentar outra vez, ou desiste."""
        self.failures += 1
        if self.failures > MAX_FAILURES:
            if self.last_sent:
                raise Doubt
            raise Stop("failed", "offline", "A conexão com o YouTube caiu. Nada foi publicado. "
                       "Tente de novo quando a internet voltar.")  # fmt: skip
        if not self.last_sent:
            self._guard()  # Cancelar vale também durante a espera.
        self._save(message="Conexão ruim. Tentando de novo")
        asked = reply.headers.get("retry-after", "") if reply else ""
        self.sleep(min(int(asked) if asked.isdigit() else 2**self.failures, 60))

    def _open_session(self) -> str:
        body = json.dumps(_resource(self.row)).encode()
        renew = False
        while True:
            try:
                accounts.count(self.db, "uploads")
                reply = google.request(
                    "POST",
                    f"{self.settings.google.upload}?uploadType=resumable"
                    "&part=snippet,status,paidProductPlacementDetails",
                    self._token(renew)
                    | {
                        "Content-Type": "application/json; charset=UTF-8",
                        "X-Upload-Content-Length": str(self.size),
                        "X-Upload-Content-Type": "video/mp4",
                    },
                    body,
                )
            except Offline:
                self._wait()
                continue
            if reply.status == 401 and not renew:
                renew = True
            elif reply.status >= 500:
                self._wait(reply)
            elif reply.status != 200:
                failed = accounts.failure(reply)
                raise Stop("failed", failed.code, f"{failed.message} Nada foi publicado.")
            else:
                url = reply.headers.get("location", "")
                if not google.is_session(self.settings.google, url):
                    raise Stop("failed", "bad_session", "O Google respondeu algo inesperado. "
                               "Nada foi publicado.")  # fmt: skip
                self._save(session=protect(url), last_part_sent=0, sent_bytes=0)
                self.last_sent = False
                return url

    def _part(self, url: str, offset: int) -> Reply | None:
        with self.path.open("rb") as file:
            file.seek(offset)
            data = file.read(google.PART)
        end = offset + len(data)
        headers = self._token() | {
            "Content-Type": "video/mp4",
            "Content-Range": f"bytes {offset}-{end - 1}/{self.size}",
        }
        if end >= self.size:
            self._save(last_part_sent=1)
            self.last_sent = True
        try:
            reply = google.request("PUT", url, headers, data)
        except Offline:
            self._wait()
            return self._ask(url)
        if reply.status in (200, 201) or (reply.status == 308 and _received(reply) > offset):
            self.failures = 0
            self._save(message="Enviando ao YouTube")
            return reply
        return self._settle(url, reply)

    def _ask(self, url: str | None) -> Reply | None:
        """Pergunta quanto chegou. None: a sessão acabou e é seguro começar outra."""
        assert url is not None  # noqa: S101
        while True:
            try:
                headers = self._token() | {"Content-Range": f"bytes */{self.size}"}
                reply = google.request("PUT", url, headers)
            except Offline:
                self._wait()
                continue
            if reply.status in (200, 201, 308):
                return reply
            return self._settle(url, reply)

    def _settle(self, url: str, reply: Reply) -> Reply | None:
        """Resposta fora do comum a uma parte ou a uma pergunta."""
        if reply.status in (404, 410):
            if self.last_sent:
                raise Doubt
            self._wait(reply)
            return None
        if reply.status == 401:
            self._token(renew=True)
        elif reply.status < 500 and reply.status != 308:
            if self.last_sent:
                raise Doubt
            failed = accounts.failure(reply)
            raise Stop("failed", failed.code, f"{failed.message} Nada foi publicado.")
        self._wait(reply)
        return self._ask(url)

    def _video(self, reply: Reply) -> dict[str, Any]:
        if isinstance(reply.data, dict) and isinstance(reply.data.get("id"), str):
            return reply.data
        raise Doubt


def _not_approved() -> Stop:
    return Stop("cancelled", "not_approved", "A aprovação caiu. O vídeo não foi publicado.")


def _received(reply: Reply) -> int:
    """`bytes=0-999` quer dizer que mil bytes chegaram. Sem o cabeçalho, nenhum."""
    end = reply.headers.get("range", "").rpartition("-")[2]
    return int(end) + 1 if end.isdigit() else 0


def _resource(row: sqlite3.Row) -> dict[str, Any]:
    status = {
        "privacyStatus": row["privacy"],  # Sem isto, o vídeo sairia público.
        "selfDeclaredMadeForKids": bool(row["made_for_kids"]),
        "containsSyntheticMedia": bool(row["synthetic"]),
    }
    if row["publish_at"]:
        status["publishAt"] = row["publish_at"]
    return {
        "snippet": {"title": row["title"], "description": row["description"]},
        "status": status,
        "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(row["paid_promotion"])},
    }


def _after(seconds: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(timespec="milliseconds")


# Depois do envio


def _check(settings: Settings, db: sqlite3.Connection, row: sqlite3.Row) -> None:
    """Pergunta ao YouTube como o vídeo está e marca quando perguntar de novo."""
    if not accounts.connected_to(db, row["channel_id"]):
        # De outro canal, um vídeo privado pareceria apagado. Volta a conferir ao reconectar.
        publications.update(db, row["id"], next_check_at=None)
        return
    checks = row["checks"] + 1
    later = _after(20 if checks < 30 else 600) if checks < 150 else None
    publications.update(db, row["id"], checks=checks, next_check_at=later)
    try:
        if row["status"] == "uncertain":
            _look_for(settings, db, row, checks)
        else:
            _read_status(settings, db, row, checks)
    except (Offline, ClipperError) as exc:
        code = exc.code if isinstance(exc, ClipperError) else "offline"
        log.warning("publicação %s: conferência falhou (%s)", row["id"], code)
        if code in ("reconnect", "not_connected", "not_configured"):
            publications.update(db, row["id"], next_check_at=None)


def _read_status(settings: Settings, db: sqlite3.Connection, row: sqlite3.Row, checks: int) -> None:
    items = accounts.read(settings, db, "videos", part="status", id=row["video_id"])["items"]
    if not items:
        # Logo depois do envio a lista pode atrasar: insistir antes de dizer que sumiu.
        if row["status"] == "sent" or checks > 30:
            publications.update(db, row["id"], status="removed", next_check_at=None,
                                message="O vídeo não está mais no YouTube.",
                                finished_at=now())  # fmt: skip
        return
    status = items[0]["status"]
    state, privacy = status.get("uploadStatus"), status.get("privacyStatus")
    if state in ("failed", "rejected"):
        why = status.get("rejectionReason") or status.get("failureReason") or "sem motivo"
        publications.update(db, row["id"], status="failed", next_check_at=None, error_code=state,
                            message=f"O YouTube recebeu, mas recusou o vídeo ({why}).",
                            finished_at=now())  # fmt: skip
    elif state == "deleted":
        publications.update(db, row["id"], status="removed", next_check_at=None,
                            message="O vídeo foi apagado no YouTube.",
                            finished_at=now())  # fmt: skip
    elif state == "processed":
        again = None
        if row["publish_at"] and privacy == "private":
            due = datetime.fromisoformat(row["publish_at"]) + timedelta(minutes=2)
            waited = datetime.now(UTC) - due
            if waited < timedelta(0):
                again = due.isoformat(timespec="milliseconds")
            elif waited < timedelta(hours=1):
                again = _after(600)
        publications.update(db, row["id"], status="sent", remote_privacy=privacy, checks=0,
                            message="O YouTube terminou de processar", next_check_at=again,
                            finished_at=row["finished_at"] or now())  # fmt: skip
    else:
        publications.update(db, row["id"], remote_privacy=privacy)


def _look_for(settings: Settings, db: sqlite3.Connection, row: sqlite3.Row, checks: int) -> None:
    """Procura nos envios do canal. Só aceita se houver um único candidato."""
    if checks >= 3:
        publications.update(db, row["id"], next_check_at=None)
    else:
        publications.update(db, row["id"], next_check_at=_after(60))
    channel = accounts.read(settings, db, "channels", part="contentDetails", mine="true")
    uploads = channel["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    found = accounts.read(
        settings, db, "playlistItems", part="snippet", playlistId=uploads, maxResults="50"
    )["items"]
    since = datetime.fromisoformat(row["created_at"]) - timedelta(minutes=1)
    known = {r[0] for r in db.execute("SELECT video_id FROM publications WHERE video_id NOT NULL")}
    match = [
        item["snippet"]["resourceId"]["videoId"]
        for item in found
        if item["snippet"]["title"] == row["title"]
        and datetime.fromisoformat(item["snippet"]["publishedAt"]) >= since
        and item["snippet"]["resourceId"]["videoId"] not in known
    ]
    if len(match) == 1:
        publications.update(db, row["id"], status="processing", video_id=match[0], checks=0,
                            next_check_at=now(), error_code=None, session=None,
                            message="Achei o vídeo no canal. Conferindo")  # fmt: skip


def _keep_channel_fresh(settings: Settings, db: sqlite3.Connection) -> None:
    account = accounts.get(db)
    if account is None or account["status"] != "connected":
        return
    if datetime.fromisoformat(account["checked_at"]) > datetime.now(UTC) - timedelta(CHANNEL_DAYS):
        return
    db.execute("UPDATE accounts SET checked_at = ? WHERE platform = 'youtube'", (now(),))
    try:
        accounts.refresh_channel(settings, db)
    except (Offline, ClipperError):
        return
