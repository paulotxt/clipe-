"""Conta do YouTube conectada: login, renovação do acesso, desconexão e cota usada."""

import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from app.core.config import HOST, Settings
from app.core.errors import ClipperError
from app.core.secrets import Credentials, credentials, protect, unprotect
from app.db.database import now
from app.publishing import google
from app.publishing.google import Offline, Reply

LOGIN_SECONDS = 600
UPLOADS_PER_DAY, UNITS_PER_DAY = 100, 10_000

NO_NETWORK = "Não consegui falar com o Google. Confira a internet e tente de novo."
RECONNECT = "O acesso ao YouTube venceu ou foi retirado. Conecte de novo em Contas."


@dataclass(frozen=True)
class Login:
    state: str
    verifier: str
    redirect: str
    expires: float


def need_credentials(settings: Settings) -> Credentials:
    found = credentials(settings.env_path)
    if found is None:
        raise ClipperError("not_configured", "O YouTube ainda não foi configurado em Contas.", 409)
    return found


def get(db: sqlite3.Connection) -> sqlite3.Row | None:
    row: sqlite3.Row | None = db.execute(
        "SELECT * FROM accounts WHERE platform = 'youtube'"
    ).fetchone()
    return row


def view(settings: Settings, db: sqlite3.Connection) -> dict[str, Any]:
    account = get(db)
    if credentials(settings.env_path) is None:
        state = "not_configured"
    else:
        state = account["status"] if account else "disconnected"
    channel = {k: account[k] for k in ("channel_id", "title", "handle")} if account else None
    used = {
        row["bucket"]: row["units"]
        for row in db.execute("SELECT bucket, units FROM api_usage WHERE day = ?", (_day(),))
    }
    return {
        "state": state,
        "channel": channel,
        "usage": {  # Só o que o Clipper gastou; o Google não informa o total.
            "uploads": used.get("uploads", 0), "uploads_limit": UPLOADS_PER_DAY,
            "units": used.get("general", 0), "units_limit": UNITS_PER_DAY,
        },
    }  # fmt: skip


def _day() -> str:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def count(db: sqlite3.Connection, bucket: str) -> None:
    db.execute(
        """INSERT INTO api_usage VALUES (?, ?, 1)
           ON CONFLICT (day, bucket) DO UPDATE SET units = units + 1""",
        (_day(), bucket),
    )


# Login


def start(settings: Settings) -> tuple[str, Login]:
    redirect = f"http://{HOST}:{settings.port}/"
    client = need_credentials(settings).client_id
    url, state, verifier = google.new_login(settings.google, client, redirect)
    return url, Login(state, verifier, redirect, time.monotonic() + LOGIN_SECONDS)


def finish(
    settings: Settings, db: sqlite3.Connection, login: Login | None, answer: dict[str, str]
) -> None:
    """`answer` é o que o Google mandou no endereço de volta."""
    expired = login is None or time.monotonic() > login.expires
    if (
        login is None
        or expired
        or not secrets.compare_digest(login.state.encode(), answer.get("state", "").encode())
    ):
        raise ClipperError("login_expired", "Este login venceu. Clique em Conectar de novo.")
    if answer.get("error") == "access_denied":
        raise ClipperError("login_denied", "Você não autorizou o Clipper. Nada foi conectado.")
    if not answer.get("code"):
        raise ClipperError("login_failed", "O Google recusou o login. Tente conectar de novo.")
    reply = _token(
        settings, grant_type="authorization_code", code=answer["code"],
        code_verifier=login.verifier, redirect_uri=login.redirect,
    )  # fmt: skip
    data = reply.data
    if reply.status != 200 or not isinstance(data, dict) or not data.get("access_token"):
        raise ClipperError("login_failed", "O Google recusou o login. Tente conectar de novo.")
    granted = str(data.get("scope", "")).split()
    if not data.get("refresh_token") or not set(google.SCOPES) <= set(granted):
        raise ClipperError(
            "missing_permission",
            "Faltou marcar as duas permissões do YouTube: enviar vídeos e ver a conta. "
            "Conecte de novo e marque as duas.",
        )
    channel = _channel(settings, db, data["access_token"])
    moment = now()
    db.execute(
        """INSERT OR REPLACE INTO accounts (platform, channel_id, title, handle, secret, status,
               connected_at, checked_at) VALUES ('youtube',?,?,?,?,'connected',?,?)""",
        (channel["id"], channel["title"], channel["handle"],
         _seal(data["refresh_token"], data), moment, moment),
    )  # fmt: skip
    # Conferências que pararam por falta de acesso voltam a andar.
    db.execute(
        """UPDATE publications SET next_check_at = ?
           WHERE channel_id = ? AND (status IN ('processing', 'uncertain')
               OR status = 'sent' AND publish_at NOT NULL AND remote_privacy = 'private')""",
        (moment, channel["id"]),
    )


def _token(settings: Settings, **fields: str) -> Reply:
    client = need_credentials(settings)
    return google.form(
        settings.google.token,
        client_id=client.client_id,
        client_secret=client.client_secret,
        **fields,
    )


def _seal(refresh: str, data: dict[str, Any]) -> bytes:
    expires = time.time() + float(data.get("expires_in", 0))
    return protect(
        json.dumps({"refresh": refresh, "access": data["access_token"], "expires": expires})
    )


def _channel(settings: Settings, db: sqlite3.Connection, token: str) -> dict[str, str]:
    reply = _read(settings, db, token, "channels", {"part": "snippet", "mine": "true"})
    items = reply.data.get("items") if isinstance(reply.data, dict) else None
    if reply.status == 200 and not items or reply.reason == "youtubeSignupRequired":
        raise ClipperError("no_channel", "Esta conta do Google não tem canal no YouTube.")
    if reply.status != 200 or not items:
        raise failure(reply)
    snippet = items[0]["snippet"]
    return {
        "id": items[0]["id"],
        "title": snippet["title"],
        "handle": snippet.get("customUrl", ""),
    }


def _read(
    settings: Settings, db: sqlite3.Connection, token: str, path: str, query: dict[str, str]
) -> Reply:
    count(db, "general")
    return google.request(
        "GET", f"{settings.google.api}/{path}?{urlencode(query)}",
        {"Authorization": f"Bearer {token}"},
    )  # fmt: skip


# Uso


def connected_to(db: sqlite3.Connection, channel_id: str) -> bool:
    account = get(db)
    return bool(
        account and account["status"] == "connected" and account["channel_id"] == channel_id
    )


def access(settings: Settings, db: sqlite3.Connection, renew: bool = False) -> str:
    """Token válido, renovado se preciso. Acesso perdido vira "conecte de novo"."""
    account = get(db)
    if account is None:
        raise ClipperError("not_connected", "Conecte o YouTube em Contas.", 409)
    if account["status"] != "connected":
        raise ClipperError("reconnect", RECONNECT, 409)
    opened = unprotect(account["secret"])
    if opened is None:
        raise _lost(db)
    keys = json.loads(opened)
    if not renew and keys["expires"] - 60 > time.time():
        return str(keys["access"])
    reply = _token(settings, grant_type="refresh_token", refresh_token=keys["refresh"])
    if reply.reason == "invalid_grant":
        raise _lost(db)
    if reply.status != 200 or not isinstance(reply.data, dict):
        raise failure(reply)
    fresh = _seal(reply.data.get("refresh_token") or keys["refresh"], reply.data)
    db.execute(
        "UPDATE accounts SET secret = ? WHERE platform = 'youtube' AND connected_at = ?",
        (fresh, account["connected_at"]),
    )
    return str(reply.data["access_token"])


def _lost(db: sqlite3.Connection) -> ClipperError:
    db.execute("UPDATE accounts SET status = 'reconnect' WHERE platform = 'youtube'")
    return ClipperError("reconnect", RECONNECT, 409)


def read(settings: Settings, db: sqlite3.Connection, path: str, **query: str) -> dict[str, Any]:
    reply = _read(settings, db, access(settings, db), path, query)
    if reply.status == 401:
        reply = _read(settings, db, access(settings, db, renew=True), path, query)
    if reply.status != 200 or not isinstance(reply.data, dict):
        raise failure(reply)
    return reply.data


def refresh_channel(settings: Settings, db: sqlite3.Connection) -> None:
    """O YouTube pede que nome de canal guardado seja renovado ao menos a cada 30 dias."""
    account = get(db)
    if account is None:
        return
    channel = _channel(settings, db, access(settings, db))
    if channel["id"] == account["channel_id"]:
        db.execute(
            "UPDATE accounts SET title = ?, handle = ?, checked_at = ? WHERE platform = 'youtube'",
            (channel["title"], channel["handle"], now()),
        )


def disconnect(settings: Settings, db: sqlite3.Connection) -> dict[str, bool]:
    """Apaga o acesso daqui e pede ao Google para cancelar. `revoked` diz se ele confirmou."""
    account = get(db)
    if account is None:
        return {"revoked": True}
    # Apagar só se nada estiver saindo: um comando só, para um envio não começar no meio.
    gone = db.execute(
        """DELETE FROM accounts WHERE platform = 'youtube' AND NOT EXISTS (
               SELECT 1 FROM publications WHERE status IN ('pending', 'sending'))"""
    ).rowcount
    if not gone:
        raise ClipperError("sending", "Há um envio em andamento. Espere ou cancele antes.", 409)
    opened = unprotect(account["secret"])
    if opened is None:
        return {"revoked": False}
    try:
        reply = google.form(settings.google.revoke, token=json.loads(opened)["refresh"])
    except Offline:
        return {"revoked": False}
    return {"revoked": reply.status == 200 or reply.reason == "invalid_token"}


REASONS = {
    "quotaExceeded": "A cota de hoje do Google acabou. Ela volta de madrugada.",
    "dailyLimitExceeded": "A cota de hoje do Google acabou. Ela volta de madrugada.",
    "rateLimitExceeded": "Muitos pedidos seguidos ao Google. Espere alguns minutos.",
    "uploadLimitExceeded": "O canal atingiu o limite de envios de hoje. Tente amanhã.",
    "youtubeSignupRequired": "Esta conta do Google não tem canal no YouTube.",
    "accessNotConfigured": "Falta ativar a YouTube Data API v3 no projeto do Google.",
    "SERVICE_DISABLED": "Falta ativar a YouTube Data API v3 no projeto do Google.",
    "invalid_client": "O Google não reconheceu a credencial. Configure de novo em Contas.",
    "invalidTitle": "O YouTube recusou o título.",
    "invalidDescription": "O YouTube recusou a descrição.",
    "invalidPublishAt": "O YouTube recusou o horário do agendamento.",
    "forbiddenPrivacySetting": "O YouTube não aceitou essa privacidade para este canal.",
    "forbidden": "O YouTube recusou o pedido. Veja no YouTube Studio se o canal pode enviar.",
}


def failure(reply: Reply) -> ClipperError:
    text = REASONS.get(reply.reason, f"O Google recusou o pedido (código {reply.reason}).")
    return ClipperError(f"google_{reply.reason}"[:60], text, 502)
