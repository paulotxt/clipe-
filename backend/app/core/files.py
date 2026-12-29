"""Escrita segura: grava em arquivo temporário na mesma pasta e renomeia ao terminar."""

import hashlib
import json
import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


@contextmanager
def atomic_path(final: Path) -> Iterator[Path]:
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = final.with_name(f".{uuid.uuid4().hex[:8]}.tmp{final.suffix}")
    try:
        yield tmp
        replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)


def replace(tmp: Path, final: Path) -> None:
    # No Windows, antivírus e indexador podem segurar o arquivo por um instante.
    for attempt in range(6):
        try:
            os.replace(tmp, final)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.2 * (attempt + 1))


def write_json(path: Path, data: Any) -> None:
    with atomic_path(path) as tmp:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def read_json(path: Path) -> Any:
    """Devolve None se o arquivo não existe ou está corrompido: a etapa será refeita."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sha256(path: Path) -> str | None:
    try:
        with path.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    except OSError:
        return None


def clean_stale_temps(folder: Path) -> None:
    """Só chamar com o worker exclusivo e sem etapa em andamento."""
    for path in folder.rglob(".*.tmp*"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue
