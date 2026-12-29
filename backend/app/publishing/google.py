"""Conversa com o Google: login, API do YouTube e envio em partes. Só biblioteca padrão."""

import base64
import hashlib
import http.client
import io
import json
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
)
PART = 8 * 1024 * 1024  # O Google exige múltiplo de 256 KB.


@dataclass(frozen=True)
class Google:
    """Endereços. Os testes trocam por um Google de mentira neste computador."""

    auth: str = "https://accounts.google.com/o/oauth2/v2/auth"
    token: str = "https://oauth2.googleapis.com/token"  # noqa: S105
    revoke: str = "https://oauth2.googleapis.com/revoke"
    api: str = "https://www.googleapis.com/youtube/v3"
    upload: str = "https://www.googleapis.com/upload/youtube/v3/videos"


class Offline(Exception):
    """Sem resposta: não dá para saber se o pedido chegou."""


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    data: Any

    @property
    def reason(self) -> str:
        """Código do erro, nos dois formatos que o Google usa."""
        error = self.data.get("error") if isinstance(self.data, dict) else None
        if isinstance(error, str):
            return error
        try:
            return str(error["errors"][0]["reason"])  # type: ignore[index]
        except (KeyError, IndexError, TypeError):
            return f"http_{self.status}"


def request(
    method: str, url: str, headers: dict[str, str] | None = None, body: bytes = b""
) -> Reply:
    """Não segue redirecionamento: no envio em partes, 308 quer dizer "continue"."""
    parts = urlsplit(url)
    link: http.client.HTTPConnection
    host = parts.hostname or ""
    if parts.scheme == "https":
        link = http.client.HTTPSConnection(host, parts.port, timeout=120)
    elif host == "127.0.0.1":  # Só o Google de mentira dos testes.
        link = http.client.HTTPConnection(host, parts.port, timeout=10)
    else:
        raise ValueError("endereço sem criptografia")
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    try:
        # Em pedaços pequenos, o limite de tempo vale para cada um: internet lenta não cai.
        size = {"Content-Length": str(len(body))}
        link.request(method, target, io.BytesIO(body), size | (headers or {}))
        answer = link.getresponse()
        raw = answer.read(5_000_000)
    except (OSError, http.client.HTTPException) as exc:
        raise Offline(type(exc).__name__) from None  # A mensagem original traz o endereço.
    finally:
        link.close()
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    return Reply(answer.status, {k.lower(): v for k, v in answer.getheaders()}, data)


def form(url: str, **fields: str) -> Reply:
    kind = {"Content-Type": "application/x-www-form-urlencoded"}
    return request("POST", url, kind, urlencode(fields).encode())


def new_login(google: Google, client_id: str, redirect: str) -> tuple[str, str, str]:
    """Devolve o endereço de login, o `state` e o segredo do PKCE."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    query = {
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "state": state, "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        "access_type": "offline",
        # Sempre pergunta a conta e a permissão: garante o token de renovação.
        "prompt": "select_account consent",
    }  # fmt: skip
    return f"{google.auth}?{urlencode(query)}", state, verifier


def is_session(google: Google, url: str) -> bool:
    """O endereço de envio recebe o vídeo e a permissão: tem de ser do Google."""
    ours, found = urlsplit(google.upload), urlsplit(url)
    host = found.hostname or ""
    return found.scheme == ours.scheme and (
        host == ours.hostname or (ours.scheme == "https" and host.endswith(".googleapis.com"))
    )
