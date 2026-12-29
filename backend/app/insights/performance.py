"""O que os números do próprio usuário mostram. Conta simples, sem IA e sem previsão.

Os números são digitados por ele. A API do YouTube não é usada aqui: as regras dela restringem
criar métricas novas e misturar os dados com classificações de fora (docs/API-LIMITS.md).
"""

import json
import sqlite3
from datetime import date, datetime
from fractions import Fraction
from statistics import median
from typing import Any

from app.core.errors import ClipperError

Row = dict[str, Any]
PLATFORMS = {"youtube": "YouTube", "tiktok": "TikTok"}
MIN_DAYS = 7  # Vídeo recém-postado ainda está juntando visualizações.
MIN_POSTS = 8  # Por rede. Abaixo disso, qualquer diferença pode ser sorte.
MIN_GROUP = 3
MIN_RATIO = 1.5
MAX_VIEWS = 100_000_000_000


def posts(db: sqlite3.Connection) -> list[Row]:
    """Vídeos finais postados, anotados ou prontos para postar, inclusive de projeto apagado."""
    rows = db.execute(
        """SELECT v.final_sha256 AS sha, v.plan_json, c.title, c.kind, p.name AS project_name,
               (SELECT marked_at FROM tiktok_marks m
                WHERE m.final_sha256 = v.final_sha256) AS tiktok_at,
               coalesce((SELECT coalesce(publish_at, finished_at, s.created_at) FROM publications s
                WHERE s.final_sha256 = v.final_sha256 AND s.status IN ('processing', 'sent')
                ORDER BY s.created_at DESC LIMIT 1),
                (SELECT marked_at FROM youtube_marks m
                 WHERE m.final_sha256 = v.final_sha256)) AS youtube_at
           FROM clip_versions v JOIN clips c ON c.id = v.clip_id
           JOIN selections s ON s.id = c.selection_id JOIN projects p ON p.id = s.project_id
           WHERE v.final_sha256 IS NOT NULL AND (
               tiktok_at IS NOT NULL OR youtube_at IS NOT NULL
               OR EXISTS (SELECT 1 FROM post_results r WHERE r.final_sha256 = v.final_sha256)
               OR EXISTS (SELECT 1 FROM approvals a WHERE a.version_id = v.id
                          AND a.revoked_at IS NULL))
           ORDER BY v.created_at DESC, v.rowid DESC"""
    ).fetchall()
    noted = {
        (row["platform"], row["final_sha256"]): {k: row[k] for k in ("posted_on", "views",
                                                                     "noted_on")}
        for row in db.execute("SELECT * FROM post_results")
    }  # fmt: skip
    found: dict[str, Row] = {}  # O mesmo vídeo pode estar em dois projetos: conta uma vez.
    for row in rows:
        plan = json.loads(row["plan_json"])
        frames = sum(b - a for a, b in plan["keep"])
        found.setdefault(row["sha"], {
            "final_sha256": row["sha"],
            "title": row["title"],
            "project_name": row["project_name"],
            "kind": row["kind"],
            "style": plan.get("style", "sem"),
            "seconds": round(float(frames / Fraction(plan["fps"])), 1),
            "suggested_on": {name: _day(row[f"{name}_at"]) for name in PLATFORMS},
            "results": {name: noted.get((name, row["sha"])) for name in PLATFORMS},
        })  # fmt: skip
    return list(found.values())


def _day(moment: str | None) -> str | None:
    """Dia no relógio deste computador."""
    if moment is None:
        return None
    day = datetime.fromisoformat(moment).astimezone().date()
    return day.isoformat() if day <= date.today() else None  # Agendado que ainda não saiu.


def save(
    db: sqlite3.Connection, platform: str, final_sha256: str, posted_on: date, views: int
) -> None:
    if final_sha256 not in {post["final_sha256"] for post in posts(db)}:
        raise ClipperError("video_not_found", "Este vídeo não está mais na lista.", 404)
    if posted_on > date.today():
        raise ClipperError("bad_date", "A data da postagem não pode ser no futuro.", 422)
    db.execute(
        "INSERT OR REPLACE INTO post_results VALUES (?, ?, ?, ?, ?)",
        (platform, final_sha256, posted_on.isoformat(), views, date.today().isoformat()),
    )


def erase(db: sqlite3.Connection, platform: str, final_sha256: str) -> None:
    db.execute(
        "DELETE FROM post_results WHERE platform = ? AND final_sha256 = ?", (platform, final_sha256)
    )


def _length(post: Row) -> str:
    if post["seconds"] <= 30:
        return "de até 30 segundos"
    return "de 31 segundos a 1 minuto" if post["seconds"] <= 60 else "de mais de 1 minuto"


def _style(post: Row) -> str:
    return "sem legenda" if post["style"] == "sem" else f"com legenda {post['style'].capitalize()}"


FEATURES = {
    "duração": _length,
    "assunto": lambda post: f"do tipo {post['kind']}",
    "legenda": _style,
}


def summary(found: list[Row]) -> list[Row]:
    """Uma rede por vez: visualização do YouTube e do TikTok não são a mesma coisa."""
    return [_platform(found, platform, name) for platform, name in PLATFORMS.items()]


def _platform(found: list[Row], platform: str, name: str) -> Row:
    noted = [post for post in found if post["results"][platform]]
    ripe = [post for post in noted if _age(post["results"][platform]) >= MIN_DAYS]
    tips = []
    if len(ripe) >= MIN_POSTS:
        for feature, label in FEATURES.items():
            tip = _compare(ripe, platform, label)
            if tip:
                tips.append({"feature": feature, **tip})
    return {
        "platform": platform,
        "name": name,
        "noted": len(noted),
        "used": len(ripe),
        "needed": MIN_POSTS,
        "min_days": MIN_DAYS,
        "tips": tips,
    }


def _age(result: Row) -> int:
    return (date.fromisoformat(result["noted_on"]) - date.fromisoformat(result["posted_on"])).days


def _compare(ripe: list[Row], platform: str, label: Any) -> Row | None:
    """O grupo que mais se destaca dos demais, se a diferença for grande o bastante."""
    groups: dict[str, list[int]] = {}
    for post in ripe:
        groups.setdefault(label(post), []).append(post["results"][platform]["views"])
    best = None
    for group, views in groups.items():
        others = [v for other, found in groups.items() if other != group for v in found]
        if min(len(views), len(others)) < MIN_GROUP:
            continue
        mine, rest = median(views), median(others)
        ratio = mine / max(rest, 1)
        if ratio >= MIN_RATIO and (best is None or ratio > best[0]):
            best = ratio, group, mine, len(views), rest, len(others)
    if best is None:
        return None
    _, group, mine, count, rest, others_count = best
    return {
        "group": group,
        "median": round(mine),
        "count": count,
        "others_median": round(rest),
        "others_count": others_count,
        "date": max(post["results"][platform]["noted_on"] for post in ripe),
    }
