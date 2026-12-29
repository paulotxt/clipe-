"""Rotas de revisão: a tela mostra, mas quem decide é o banco."""

import os
import subprocess
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import Config, Db
from app.core.errors import ClipperError
from app.db import jobs, review
from app.editing.captions import DEFAULT, Style

router = APIRouter(prefix="/api")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaptionIn(Strict):
    id: int
    text: str = Field(max_length=1000)
    strong: str = Field(
        "", max_length=200, description="Palavra em destaque. Vazio: nenhuma. Sem o campo: mantém"
    )
    cut: list[int] = Field([], max_length=200, description="Palavras ouvidas a tirar do vídeo")


class YouTubeIn(Strict):
    title: str = Field(max_length=1000)
    description: str = Field(max_length=10000)
    hashtags: str = Field(max_length=1000)


class TikTokIn(Strict):
    caption: str = Field(max_length=10000)
    hashtags: str = Field(max_length=1000)


class ClipIn(Strict):
    """Só os campos enviados mudam."""

    start: float = Field(0, ge=0, allow_inf_nan=False)
    end: float = Field(0, ge=0, allow_inf_nan=False)
    layout: Literal["auto", "center", "blur", "camera"] = "auto"
    style: Style = DEFAULT
    hook: str = Field("", max_length=1000)
    captions: list[CaptionIn] = Field([], max_length=500)
    youtube: YouTubeIn | None = None
    tiktok: TikTokIn | None = None


class SeenIn(Strict):
    """O que estava na tela quando o usuário aprovou."""

    version_id: str
    preview_sha256: str
    texts_sha256: str


@router.get("/projects/{project_id}/clips")
def list_clips(project_id: str, db: Db) -> list[dict[str, Any]]:
    return review.current(db, project_id)


@router.post("/projects/{project_id}/previews", status_code=202)
def refresh_previews(project_id: str, db: Db) -> dict[str, str]:
    """Refaz as prévias desatualizadas."""
    return {"job_id": jobs.create(db, project_id, jobs.RenderOrder("preview", pending=True))}


@router.post("/projects/{project_id}/export", status_code=202)
def export_all(project_id: str, db: Db) -> dict[str, str]:
    return {"job_id": review.export_all(db, project_id)}


@router.get("/clips/{clip_id}")
def get_clip(clip_id: str, db: Db, config: Config) -> dict[str, Any]:
    return review.detail(config, db, clip_id)


@router.patch("/clips/{clip_id}")
def edit_clip(clip_id: str, body: ClipIn, db: Db, config: Config) -> dict[str, Any]:
    clip = review.edit(config, db, clip_id, body.model_dump(exclude_unset=True))
    if clip["preview_outdated"]:
        try:
            jobs.create(db, clip["project_id"], jobs.RenderOrder("preview", pending=True))
        except ClipperError:
            pass  # Já há tarefa: se for de prévias, ela pega este corte; se não, a tela oferece.
    return clip


@router.post("/clips/{clip_id}/approve")
def approve(clip_id: str, body: SeenIn, db: Db) -> dict[str, Any]:
    return review.approve(db, clip_id, body.model_dump())


@router.post("/clips/{clip_id}/reject")
def reject(clip_id: str, db: Db) -> dict[str, Any]:
    return review.reject(db, clip_id)


@router.post("/clips/{clip_id}/reopen")
def reopen(clip_id: str, db: Db) -> dict[str, Any]:
    return review.reopen(db, clip_id)


@router.post("/clips/{clip_id}/export", status_code=202)
def export(clip_id: str, db: Db) -> dict[str, str]:
    return {"job_id": review.export(db, clip_id)}


@router.post("/clips/{clip_id}/folder")
def open_folder(clip_id: str, db: Db, config: Config) -> dict[str, bool]:
    clip = review.get(db, clip_id)
    approved = review.approval(db, clip)
    if approved and approved["final_path"] and Path(approved["final_path"]).is_file():
        # Abre com o vídeo final já selecionado: a pasta tem também prévias e outros cortes.
        explorer = Path(os.environ["SYSTEMROOT"]) / "explorer.exe"
        subprocess.Popen([explorer, "/select,", approved["final_path"]])  # noqa: S603
        return {"ok": True}
    folder = config.project_dir(clip["project_id"]) / "cortes"
    if not folder.is_dir():
        raise ClipperError("file_not_found", "A pasta dos vídeos ainda não existe.", 404)
    os.startfile(folder)  # noqa: S606
    return {"ok": True}


@router.get("/ready")
def ready(db: Db) -> list[dict[str, Any]]:
    return review.ready(db)


@router.get("/versions/{version_id}/{kind}")
def video(
    version_id: str, kind: Literal["preview", "final"], db: Db, download: bool = False
) -> FileResponse:
    path = review.file(db, version_id, kind)
    return FileResponse(path, media_type="video/mp4", filename=path.name if download else None)
