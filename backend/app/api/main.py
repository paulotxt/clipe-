import json
import mimetypes
import sqlite3
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import sources
from app.analysis.provider import ClaudeCode
from app.api import care
from app.api import publish as publish_routes
from app.api import review as review_routes
from app.api.deps import Db
from app.core.config import SCREENS, Settings, load_settings
from app.core.errors import ClipperError
from app.core.files import read_json
from app.db import jobs, projects, review, selections, versions
from app.db.database import migrate
from app.editing.captions import NAMES, Style
from app.publishing.accounts import NO_NETWORK
from app.publishing.google import Offline
from app.transcription import transcriber

WORKER_TIMEOUT = 15
PROTECTION = {
    # `data:` é só o ícone da aba. Nada de script ou estilo escrito dentro da página.
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
mimetypes.add_type("image/webp", ".webp")  # O Python 3.12 não conhece, e com nosniff isso conta.


class Rights(BaseModel):
    model_config = ConfigDict(extra="forbid")
    basis: Literal["own", "authorized"] = Field(description="own: é meu; authorized: autorizado")
    note: str = Field("", max_length=2000, description="Quem autorizou e onde está o registro")


class SelectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["opus", "sonnet", "haiku"] | None = None
    budget_usd: float | None = Field(None, gt=0, le=50, description="Teto desta análise")
    style: Style | None = None
    layout: Literal["auto", "center", "blur", "camera"] | None = None
    plays: bool = Field(False, description="Procura também jogadas sem fala, por imagens do vídeo")


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(
        min_length=1, max_length=4000, description="Caminho completo ou link direto do vídeo"
    )
    rights: Rights
    name: str | None = Field(None, max_length=200)
    selection: SelectionIn | None = Field(None, description="Vazio: só transcreve")
    language: str | None = Field(
        None, pattern="^[a-z]{2,3}$", description="pt, en... Vazio: detecta"
    )


class RenderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quality: Literal["preview", "final"] = "preview"
    layout: Literal["auto", "center", "blur", "camera"] | None = None
    style: Style | None = None
    position: int | None = Field(None, ge=1, description="Número do corte. Vazio: todos")


FIELD_HELP = {
    "quality": "Escolha a qualidade: preview ou final.",
    "layout": "Escolha o enquadramento: auto, center, blur ou camera.",
    "style": f"Escolha o estilo: {', '.join(NAMES)}.",
    "start": "Informe o começo do corte em segundos.",
    "end": "Informe o fim do corte em segundos.",
    "selection": "Confira o modelo e o teto da análise.",
    "position": "Informe o número do corte.",
    "model": "Escolha o modelo: opus, sonnet ou haiku.",
    "budget_usd": "O teto precisa ficar entre 0 e 50 dólares.",
    "posted_on": "Informe a data em que você postou.",
    "views": "Informe as visualizações em número inteiro, sem letras.",
    "privacy": "Escolha a privacidade: privado, não listado ou público.",
    "publish_at": "Informe a data e a hora do agendamento.",
    "made_for_kids": "Responda se o vídeo é feito para crianças.",
    "synthetic": "Responda se o vídeo tem conteúdo sintético realista.",
    "paid_promotion": "Responda se o vídeo tem promoção paga.",
    "source": "Informe o caminho completo do vídeo ou um link direto.",
    "rights": "Declare os direitos sobre o vídeo: se é seu ou se foi autorizado, e por quem.",
    "name": "O nome precisa ter até 200 letras.",
    "language": 'Informe o idioma como "pt" ou "en", ou deixe vazio para detectar.',
}


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        migrate(config.db_path)
        yield

    app = FastAPI(
        title="Clipper", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    # Impede que um site aberto no navegador alcance a API trocando o DNS para 127.0.0.1.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def same_origin(request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Outro site aberto no navegador não pode aprovar nem mudar nada por aqui."""
        response = _foreign(request) or await call_next(request)
        response.headers.update(PROTECTION)
        if not request.url.path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    def _foreign(request: Request) -> Response | None:
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site", "same-origin")
            foreign = origin is not None and origin != f"http://{request.headers.get('host')}"
            if foreign or site not in ("same-origin", "none"):
                return _error(403, "foreign_origin", "Pedido recusado: veio de outro site.")
        return None

    app.state.settings = config
    app.state.login, app.state.login_error = None, ""
    app.include_router(review_routes.router)
    app.include_router(publish_routes.router)
    app.include_router(care.router)

    @app.exception_handler(ClipperError)
    async def on_clipper_error(_: Request, exc: ClipperError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(Offline)
    async def on_offline(_: Request, __: Offline) -> JSONResponse:
        return _error(502, "offline", NO_NETWORK)

    @app.exception_handler(RequestValidationError)
    async def on_invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [str(e["loc"][1]) if len(e["loc"]) > 1 else "" for e in exc.errors()]
        text = next((FIELD_HELP[f] for f in fields if f in FIELD_HELP), "Pedido inválido.")
        return _error(422, "invalid_request", text)

    @app.get("/api/health")
    def health(db: Db) -> dict[str, Any]:
        row = db.execute("SELECT seen_at FROM worker_status").fetchone()
        return {"ok": True, "worker_on": bool(row and time.time() - row[0] < WORKER_TIMEOUT)}

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn, db: Db) -> dict[str, Any]:
        adapter, ref = sources.resolve(config, body.source)
        wanted = _selection(config, body.selection) if body.selection else None
        project_id, _ = projects.create(
            db,
            projects.NewProject(
                name=(body.name or "").strip() or adapter.display_name(ref),
                source_kind=adapter.kind,
                source_ref=ref,
                rights_basis=body.rights.basis,
                rights_note=body.rights.note,
                language=body.language,
            ),
            wanted,
        )
        return _project(db, project_id)

    @app.get("/api/projects")
    def list_projects(db: Db) -> list[dict[str, Any]]:
        rows = db.execute(
            "SELECT id FROM projects WHERE deleted_at IS NULL ORDER BY created_at DESC"
        ).fetchall()
        return [_project(db, row["id"]) for row in rows]

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str, db: Db) -> dict[str, Any]:
        return _project(db, project_id)

    @app.get("/api/projects/{project_id}/transcript")
    def get_transcript(project_id: str, db: Db) -> Any:
        projects.get(db, project_id)
        row = db.execute(
            "SELECT path FROM transcripts WHERE project_id = ?", (project_id,)
        ).fetchone()
        data = read_json(config.project_dir(project_id) / "transcript/transcript.json")
        if row is None or data is None:
            raise ClipperError("transcript_not_ready", "A transcrição ainda não está pronta.", 404)
        return data

    @app.post("/api/projects/{project_id}/selection", status_code=202)
    def select_clips(project_id: str, body: SelectionIn, db: Db) -> dict[str, Any]:
        wanted = _selection(config, body)
        return _job(db, jobs.get(db, selections.request(db, project_id, wanted)))

    @app.get("/api/projects/{project_id}/selection")
    def get_selection(project_id: str, db: Db) -> dict[str, Any]:
        return selections.latest(db, project_id)

    @app.post("/api/projects/{project_id}/render", status_code=202)
    def render_clips(project_id: str, body: RenderIn, db: Db) -> dict[str, Any]:
        projects.get(db, project_id)
        versions.clips_to_render(db, project_id, body.position)
        if body.quality == "final":  # Aqui só sai final de corte aprovado, um por vez.
            raise ClipperError(
                "not_approved", "O vídeo final sai pelo corte aprovado, na tela de revisão.", 409
            )
        order = jobs.RenderOrder(body.quality, body.layout, body.position, body.style)
        return _job(db, jobs.get(db, jobs.create(db, project_id, order)))

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return {
            "data_dir": str(config.data_dir),
            "ai_models": selections.MODELS,
            "ai_model": config.ai_model,
            "ai_budget_usd": config.ai_budget_usd,
            "whisper_model": transcriber.choose_model(config.whisper_model),
            "rights": projects.RIGHTS_TEXT,
        }

    @app.get("/api/ai")
    def check_ai() -> dict[str, str]:
        """Conferência do Claude Code, sem gastar IA."""
        return asdict(ClaudeCode(config.data_dir / "ia").check())

    @app.post("/api/pick-file")
    def pick_file() -> dict[str, str | None]:
        return {"path": publish_routes.pick("video")}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, db: Db) -> dict[str, Any]:
        return _job(db, jobs.get(db, job_id))

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, db: Db) -> dict[str, Any]:
        return _job(db, jobs.request_cancel(db, job_id))

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str, db: Db) -> dict[str, Any]:
        return _job(db, jobs.retry(db, job_id))

    if SCREENS.is_dir():
        app.mount("/", StaticFiles(directory=SCREENS, html=True))
    return app


def _selection(config: Settings, body: SelectionIn) -> jobs.SelectOrder:
    """Pela tela, as prévias saem logo depois da escolha, mesmo com a página fechada."""
    videos = jobs.RenderOrder("preview", body.layout, style=body.style, pending=True)
    return replace(selections.order(config, body.model, body.budget_usd, body.plays), then=videos)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _job(db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    keys = ("id", "project_id", "kind", "status", "stage", "progress", "message", "error_code")
    ai = None
    if row["kind"] == "select":
        ai = {
            "model": row["ai_model"],
            "budget_usd": row["ai_budget_usd"],
            "estimate_usd": row["ai_estimate_usd"],
            "spent_usd_estimate": round(selections.spent(db, row["id"]), 4),
        }
    return {key: row[key] for key in keys} | {
        "cancel_requested": bool(row["cancel_requested"]),
        "ai": ai,
    }


def _project(db: sqlite3.Connection, project_id: str) -> dict[str, Any]:
    row = projects.get(db, project_id)
    job = db.execute(
        "SELECT * FROM jobs WHERE project_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    counts = {"total": 0, "ready": 0, "approved": 0, "exported": 0, "rejected": 0, "draft": 0}
    for clip in review.current(db, project_id):
        counts["total"] += 1
        counts[clip["status"]] += 1
    transcript = db.execute(
        "SELECT language, model, word_count FROM transcripts WHERE project_id = ?", (project_id,)
    ).fetchone()
    keys = ("id", "name", "source_kind", "source_ref", "language", "created_at")
    return {key: row[key] for key in keys} | {
        "rights": {
            "basis": row["rights_basis"],
            "note": row["rights_note"],
            "text": row["rights_text"],
            "declared_at": row["rights_declared_at"],
        },
        "duration": json.loads(row["probe_json"])["duration"] if row["probe_json"] else None,
        "job": _job(db, job) if job else None,
        "clips": counts,
        "transcript": dict(transcript) if transcript else None,
    }
