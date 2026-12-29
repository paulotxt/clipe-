"""Espaço em disco. Só apaga o que o Clipper criou e sabe refazer, ou um projeto a pedido.

O vídeo do usuário fica fora de `data/projects` e nunca entra aqui. Já o vídeo baixado de um link
fica na pasta do projeto: a limpeza não o oferece, mas apagar o projeto o leva junto.
"""

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.errors import ClipperError
from app.db import jobs, projects, review
from app.db.database import now, transaction

Row = dict[str, Any]
KINDS = {
    "old": "Vídeos de versões substituídas",
    "audio": "Áudio de trabalho, refeito se precisar",
    "deleted": "Restos de projetos apagados",
}
FOLDERS = {  # Só para mostrar: nada aqui entra na limpeza.
    "avaliacao": "Vídeos de avaliação; o Clipper nunca apaga",
    "janela": "Janela do programa; o cache é limpo ao abrir",
    "copias": "Cópias de segurança",
    "ia": "Respostas da IA, para não gastar de novo",
    "logs": "Registros de funcionamento",
}
LIVE = "('pending', 'sending', 'processing', 'uncertain')"


@dataclass(frozen=True)
class Item:
    kind: str
    project_id: str
    path: Path
    size: int
    version_id: str = ""
    quality: str = ""


def size(path: Path) -> int:
    """Bytes de um arquivo ou de uma pasta inteira. O que some no meio conta zero."""
    total = 0
    for file in [path, *path.rglob("*")] if path.is_dir() else [path]:
        try:
            total += file.stat().st_size if file.is_file() else 0
        except OSError:
            continue
    return total


def view(settings: Settings, db: sqlite3.Connection) -> Row:
    folder = settings.data_dir
    items = cleanable(settings, db)
    groups = []
    for kind, name in KINDS.items():
        mine = [item for item in items if item.kind == kind]
        if mine:
            groups.append({"name": name, "count": len(mine), "bytes": sum(i.size for i in mine)})
    rows = db.execute("SELECT id, name FROM projects WHERE deleted_at IS NULL")
    each = [{"id": r["id"], "name": r["name"], "bytes": size(settings.project_dir(r["id"]))}
            for r in rows]  # fmt: skip
    return {
        "free": shutil.disk_usage(folder).free,
        "total": size(folder),
        "folders": [
            {"folder": key, "name": name, "bytes": size(folder / key)}
            for key, name in FOLDERS.items()
        ],
        "projects": sorted(each, key=lambda p: -p["bytes"]),
        "cleanable": {"groups": groups, "bytes": sum(i.size for i in items), "token": token(items)},
    }


def token(items: list[Item]) -> str:
    """Identifica a lista exata que a tela mostrou."""
    text = json.dumps(sorted((str(i.path), i.size) for i in items))
    return hashlib.sha256(text.encode()).hexdigest()


def cleanable(settings: Settings, db: sqlite3.Connection) -> list[Item]:
    found: list[Item] = []
    for project in db.execute("SELECT * FROM projects").fetchall():
        folder = settings.project_dir(project["id"])
        if not folder.is_dir():
            continue
        if project["deleted_at"]:
            found.append(Item("deleted", project["id"], folder, size(folder)))
        elif jobs.active(db, project["id"]) is None:
            found += _old_videos(db, project["id"], folder)
            audio = folder / "audio"
            if audio.is_dir() and _audio_is_spare(db, project):
                found.append(Item("audio", project["id"], audio, size(audio)))
    return found


def _audio_is_spare(db: sqlite3.Connection, project: sqlite3.Row) -> bool:
    """Dá para extrair de novo, e nenhum corte está em revisão, que usa o som para achar bordas."""
    try:
        stat = Path(project["source_path"] or "").stat()
    except OSError:
        return False
    if (stat.st_size, stat.st_mtime_ns) != (project["source_size"], project["source_mtime_ns"]):
        return False
    clips = review.current(db, project["id"])
    return bool(clips) and all(c["status"] in ("exported", "rejected") for c in clips)


def _old_videos(db: sqlite3.Connection, project_id: str, folder: Path) -> list[Item]:
    """Prévias e finais que outra versão já substituiu. O que está em uso nunca entra."""
    rows = db.execute(
        """SELECT v.*,
                v.number = (SELECT max(number) FROM clip_versions n
                            WHERE n.clip_id = v.clip_id) AS newest,
                v.number = (SELECT max(number) FROM clip_versions n
                            WHERE n.clip_id = v.clip_id AND preview_path IS NOT NULL) AS watched,
                EXISTS (SELECT 1 FROM approvals a
                        WHERE a.version_id = v.id AND a.revoked_at IS NULL) AS approved
            FROM clip_versions v JOIN clips c ON c.id = v.clip_id
            JOIN selections s ON s.id = c.selection_id WHERE s.project_id = ?""",
        (project_id,),
    ).fetchall()
    keep = {
        Path(row[0]).resolve()
        for row in db.execute(f"SELECT final_path FROM publications WHERE status IN {LIVE}")  # noqa: S608
    }
    old: list[Item] = []
    for row in rows:
        for quality in ("preview", "final"):
            if not row[f"{quality}_path"]:
                continue
            path = Path(row[f"{quality}_path"]).resolve()
            in_use = row["newest"] or row["approved"] or (quality == "preview" and row["watched"])
            if in_use:
                keep.add(path)
            elif path.is_relative_to(folder.resolve()) and path.is_file():
                old.append(Item("old", project_id, path, size(path), row["id"], quality))
    return [item for item in old if item.path not in keep]


def clean(settings: Settings, db: sqlite3.Connection, shown: str) -> Row:
    """Apaga exatamente a lista que a tela mostrou. Se ela mudou, recusa e pede nova olhada."""
    freed, skipped = 0, 0
    with transaction(db):  # Nenhuma tarefa nem envio começa enquanto os arquivos saem.
        items = cleanable(settings, db)
        if token(items) != shown:
            raise ClipperError(
                "list_changed", "A lista mudou desde que você abriu. Confira de novo.", 409
            )
        for item in items:
            try:
                shutil.rmtree(item.path) if item.path.is_dir() else item.path.unlink()
            except FileNotFoundError:
                pass
            except OSError:  # Aberto em outro programa ou no player.
                skipped += 1
                freed += max(item.size - size(item.path), 0)
                continue
            freed += item.size
            if item.version_id:
                # Só o caminho: mexer no hash derrubaria a aprovação do corte.
                db.execute(
                    f"UPDATE clip_versions SET {item.quality}_path = NULL WHERE id = ?",  # noqa: S608
                    (item.version_id,),
                )
    return {"freed": freed, "skipped": skipped}


def delete_project(settings: Settings, db: sqlite3.Connection, project_id: str) -> Row:
    """Apaga a pasta do projeto. A linha no banco fica, para o histórico e contra repetição."""
    folder = settings.project_dir(project_id)
    with transaction(db):
        projects.get(db, project_id)
        if jobs.active(db, project_id):
            raise ClipperError(
                "job_active", "Este projeto tem uma tarefa em andamento. Cancele antes.", 409
            )
        sending = db.execute(
            """SELECT 1 FROM publications p JOIN clips c ON c.id = p.clip_id
               JOIN selections s ON s.id = c.selection_id
               WHERE s.project_id = ? AND p.status IN ('pending', 'sending')""",
            (project_id,),
        ).fetchone()
        if sending:
            raise ClipperError("sending", "Há um envio em andamento. Espere ou cancele antes.", 409)
        db.execute(
            """UPDATE approvals SET revoked_at = ? WHERE revoked_at IS NULL AND clip_id IN (
                   SELECT c.id FROM clips c JOIN selections s ON s.id = c.selection_id
                   WHERE s.project_id = ?)""",
            (now(), project_id),
        )
        db.execute("UPDATE projects SET deleted_at = ? WHERE id = ?", (now(), project_id))
    before = size(folder)
    shutil.rmtree(folder, ignore_errors=True)
    left = size(folder)  # Sobra aparece em "Restos de projetos apagados".
    return {"freed": before - left, "left": left}
