"""Rotas de desempenho, espaço em disco e cópia de segurança."""

import os
import subprocess
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import Config, Db
from app.api.publish import pick
from app.db import backup, storage
from app.insights import performance, references

router = APIRouter(prefix="/api")


class ResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Literal["youtube", "tiktok"]
    final_sha256: str
    posted_on: date
    views: int = Field(ge=0, le=performance.MAX_VIEWS)


class EraseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: Literal["youtube", "tiktok"]
    final_sha256: str


class CleanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str


@router.get("/performance")
def get_performance(db: Db, config: Config) -> dict[str, Any]:
    posts = performance.posts(db)
    return {
        "posts": posts,
        "platforms": performance.summary(posts),
        "references": references.load(config),
    }


@router.put("/performance")
def save_result(body: ResultIn, db: Db, config: Config) -> dict[str, Any]:
    performance.save(db, body.platform, body.final_sha256, body.posted_on, body.views)
    return get_performance(db, config)


@router.delete("/performance")
def erase_result(body: EraseIn, db: Db, config: Config) -> dict[str, Any]:
    performance.erase(db, body.platform, body.final_sha256)
    return get_performance(db, config)


@router.post("/references/open")
def open_references(config: Config) -> dict[str, bool]:
    notepad = Path(os.environ["SYSTEMROOT"]) / "System32" / "notepad.exe"
    subprocess.Popen([notepad, references.path(config)])
    return {"ok": True}


@router.get("/storage")
def get_storage(db: Db, config: Config) -> dict[str, Any]:
    return storage.view(config, db) | {"backup": get_backup(config)}


@router.get("/backup")
def get_backup(config: Config) -> dict[str, Any]:
    own = backup.folder(config)
    last = backup.last(own)
    return {
        "folder": str(own),
        "last": backup.made_at(last) if last else None,
        "second": backup.second(config),
    }


@router.post("/storage/clean")
def clean(body: CleanIn, db: Db, config: Config) -> dict[str, int]:
    return storage.clean(config, db, body.token)


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, db: Db, config: Config) -> dict[str, int]:
    return storage.delete_project(config, db, project_id)


@router.post("/backup")
def save_backup(config: Config) -> dict[str, str | None]:
    """O usuário escolhe a pasta: em outro disco, a cópia sobrevive a um defeito neste."""
    chosen = pick("folder")
    return {"path": str(backup.make(config, Path(chosen))) if chosen else None}


@router.post("/backup/second")
def choose_second(config: Config) -> dict[str, Any]:
    """A pasta da segunda cópia diária. Faz a primeira na hora."""
    chosen = pick("folder")
    if chosen:
        backup.choose_second(config, Path(chosen))
    return get_backup(config)


@router.delete("/backup/second")
def forget_second(config: Config) -> dict[str, Any]:
    backup.forget_second(config)
    return get_backup(config)
