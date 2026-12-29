"""Rotas de contas e publicação. Publicar exige a confirmação completa que a tela mostrou."""

import subprocess
import sys
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import Config, Db
from app.core.config import SCREENS
from app.core.errors import ClipperError
from app.core.secrets import import_credentials
from app.publishing import accounts, marks, publications, schedule, tiktok
from app.publishing.google import Offline

router = APIRouter()


class PublishIn(BaseModel):
    """Tudo obrigatório: nenhuma declaração tem resposta de fábrica."""

    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[\w-]{16,64}$", description="Um por confirmação")
    version_id: str
    final_sha256: str
    texts_sha256: str
    channel_id: str
    privacy: Literal["private", "unlisted", "public"]
    publish_at: str | None = Field(max_length=40, description="Data com fuso. Vazio: sem agendar")
    made_for_kids: bool
    synthetic: bool
    paid_promotion: bool


class MarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    final_sha256: str
    posted: bool


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clip_id: str
    platform: Literal["youtube", "tiktok"]
    planned_at: str | None = Field(max_length=40, description="Data com fuso. Vazio: tira")


def pick(kind: str) -> str | None:
    """Abre a janela do Windows: o navegador não informa o caminho do arquivo."""
    run = subprocess.run(
        [sys.executable, "-m", "app.core.pick_file", kind], capture_output=True, check=False
    )
    if run.returncode:
        raise ClipperError("picker_failed", "Não consegui abrir a janela do Windows.", 500)
    return run.stdout.decode("utf-8") or None


@router.get("/", include_in_schema=False)
def home(request: Request, db: Db, config: Config) -> Response:
    """A tela. É também para cá que o Google devolve o usuário depois do login."""
    answer = dict(request.query_params)
    if "state" in answer and ("code" in answer or "error" in answer):
        login = request.app.state.login
        if login and login.state == answer["state"]:
            request.app.state.login = None  # Vale uma vez só.
        request.app.state.login_error = ""
        try:
            accounts.finish(config, db, login, answer)
        except ClipperError as exc:
            # Reabrir o endereço de volta com a conta já conectada não é erro.
            if exc.code != "login_expired" or accounts.view(config, db)["state"] != "connected":
                request.app.state.login_error = exc.message
        except Offline:
            request.app.state.login_error = accounts.NO_NETWORK
        return RedirectResponse("/#/contas", 303)  # Tira o código do endereço e do histórico.
    if not (SCREENS / "index.html").is_file():
        raise ClipperError("no_screens", "A tela ainda não foi montada. Veja docs/SETUP.md.", 404)
    return FileResponse(SCREENS / "index.html")


@router.get("/api/accounts")
def get_accounts(request: Request, db: Db, config: Config) -> dict[str, Any]:
    return {
        "youtube": accounts.view(config, db) | {"error": request.app.state.login_error},
        "tiktok": {"state": "manual"},  # Sem conexão: a revisão do TikTok recusa app pessoal (D48).
    }


@router.post("/api/accounts/youtube/credentials")
def choose_credentials(db: Db, config: Config) -> dict[str, bool]:
    if accounts.get(db):
        raise ClipperError("connected", "Desconecte o YouTube antes de trocar a credencial.", 409)
    path = pick("credential")
    if path is None or config.env_path is None:
        return {"saved": False}
    import_credentials(config.env_path, Path(path))
    return {"saved": True}


@router.post("/api/accounts/youtube/connect")
def connect(request: Request, config: Config) -> dict[str, str]:
    url, request.app.state.login = accounts.start(config)
    request.app.state.login_error = ""
    return {"url": url}


@router.post("/api/accounts/youtube/disconnect")
def disconnect(request: Request, db: Db, config: Config) -> dict[str, bool]:
    request.app.state.login_error = ""
    return accounts.disconnect(config, db)


@router.get("/api/clips/{clip_id}/publish")
def draft(clip_id: str, db: Db, config: Config) -> dict[str, Any]:
    return publications.draft(config, db, clip_id)


@router.post("/api/clips/{clip_id}/publish", status_code=202)
def publish(clip_id: str, body: PublishIn, db: Db, config: Config) -> dict[str, Any]:
    return publications.create(config, db, clip_id, body.model_dump())


@router.get("/api/clips/{clip_id}/tiktok")
def tiktok_draft(clip_id: str, db: Db) -> dict[str, Any]:
    return tiktok.draft(db, clip_id)


@router.post("/api/clips/{clip_id}/tiktok")
def tiktok_mark(clip_id: str, body: MarkIn, db: Db) -> dict[str, Any]:
    """Anota que o usuário postou à mão, ou desfaz. Não envia nada."""
    act = marks.mark if body.posted else marks.unmark
    act(db, "tiktok", clip_id, body.final_sha256)
    return tiktok.draft(db, clip_id)


@router.post("/api/clips/{clip_id}/youtube")
def youtube_mark(clip_id: str, body: MarkIn, db: Db, config: Config) -> dict[str, Any]:
    """O mesmo para o YouTube, quando o usuário posta à mão. Não envia nada."""
    act = marks.mark if body.posted else marks.unmark
    act(db, "youtube", clip_id, body.final_sha256)
    return publications.draft(config, db, clip_id)


@router.get("/api/schedule")
def get_schedule(db: Db) -> dict[str, Any]:
    return schedule.view(db)


@router.post("/api/schedule")
def save_schedule(
    body: Annotated[list[PlanIn], Field(min_length=1, max_length=200)], db: Db
) -> dict[str, Any]:
    """Guarda quando o usuário pretende postar. É só um lembrete: nada é enviado."""
    schedule.save(db, [item.model_dump() for item in body])
    return schedule.view(db)


@router.get("/api/publications")
def history(db: Db) -> list[dict[str, Any]]:
    return publications.history(db)


@router.post("/api/publications/{publication_id}/cancel")
def cancel(publication_id: str, db: Db) -> dict[str, Any]:
    return publications.cancel(db, publication_id)


@router.post("/api/publications/{publication_id}/check")
def check(publication_id: str, db: Db) -> dict[str, Any]:
    return publications.check_now(db, publication_id)


@router.post("/api/publications/{publication_id}/release")
def release(publication_id: str, db: Db) -> dict[str, Any]:
    return publications.release(db, publication_id)
