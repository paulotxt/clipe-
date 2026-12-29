"""Referências de fora: um arquivo que o usuário edita. Cada uma traz fonte, link e data."""

import json
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.core.config import Settings
from app.core.files import atomic_path

Row = dict[str, Any]
MODEL = Path(__file__).with_name("referencias.json")
FIELDS = ("dica", "rede", "fonte", "link", "data")
OLD_DAYS = 180
MAX_BYTES = 500_000


def path(settings: Settings) -> Path:
    """Cópia do usuário. Atualizar o programa não mexe nela."""
    target = settings.data_dir / "referencias.json"
    if not target.exists():
        with atomic_path(target) as tmp:
            tmp.write_bytes(MODEL.read_bytes())
    return target


def load(settings: Settings) -> Row:
    """Item com problema fica de fora, com o motivo. Um erro não esconde os outros."""
    file = path(settings)
    items: list[Row] = []
    problems: list[str] = []
    try:
        if file.stat().st_size > MAX_BYTES:
            raise ValueError
        data = json.loads(file.read_text(encoding="utf-8-sig"))  # O Bloco de Notas põe BOM.
        if not isinstance(data, list):
            raise ValueError
    except (OSError, ValueError, RecursionError) as exc:
        line = f" Veja a linha {exc.lineno}." if isinstance(exc, json.JSONDecodeError) else ""
        return {"path": str(file), "items": [],
                "problems": [f"Não consegui ler o arquivo de referências.{line}"]}  # fmt: skip
    for number, item in enumerate(data, 1):
        problem = _problem(item)
        if problem:
            problems.append(f"Referência {number} ficou de fora: {problem}")
            continue
        age = (date.today() - date.fromisoformat(item["data"])).days
        items.append({k: item[k].strip() for k in FIELDS} | {"outdated": age > OLD_DAYS})
    return {"path": str(file), "items": items, "problems": problems}


def _problem(item: Any) -> str:
    if not isinstance(item, dict):
        return "formato errado."
    for field in FIELDS:
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            return f'falta o campo "{field}".'
        if len(value) > 1000:
            return f'o campo "{field}" está longo demais.'
    try:
        link = urlsplit(item["link"].strip())
        valid = link.scheme in ("http", "https") and bool(link.hostname)
    except ValueError:
        valid = False
    if not valid:
        return "o link precisa começar com https://."
    try:
        day = date.fromisoformat(item["data"].strip())
        item["data"] = day.isoformat()
    except ValueError:
        return "a data precisa ser como 2026-12-27."
    return "a data está no futuro." if day > date.today() else ""
