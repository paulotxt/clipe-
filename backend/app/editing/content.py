"""O que o corte diz: linhas da legenda e textos de cada rede, com o que falta preenchido."""

import hashlib
import json
from pathlib import Path
from typing import Any

from app.analysis.lines import Line, edges
from app.analysis.texts import is_portuguese

Row = dict[str, Any]


def stored(clip: Row) -> Row | None:
    data: Row | None = json.loads(clip["texts_json"] or "null")
    return data


def posts(clip: Row) -> Row:
    """Textos de publicação. O corte sem textos da IA sai com o título e o resto vazio."""
    extra = stored(clip) or {}
    return {
        "youtube": extra.get("youtube")
        or {"title": clip["title"], "description": "", "hashtags": []},
        "tiktok": extra.get("tiktok") or {"caption": clip["title"], "hashtags": []},
    }


def posts_sha256(clip: Row) -> str:
    return hashlib.sha256(json.dumps(posts(clip), sort_keys=True).encode()).hexdigest()


def complete(
    clip: Row, start: float, end: float, words: list[Row], lines: list[Line], language: str
) -> Row:
    """Textos do corte. Se ele mudou de tamanho, com uma linha para cada fala que entrou.

    Esticar o corte traz fala que a IA não revisou. Em português ela entra como foi ouvida; em
    outro idioma fica sem legenda, marcada como pendente, até o usuário traduzir.
    """
    known = stored(clip)
    language = known["language"] if known else language
    rows = list(known["captions"]) if known else []
    if known and (start, end) == (clip["start_s"], clip["end_s"]):
        lines = []
    covered = {i for row in rows for i in range(row["first"], row["last"] + 1)}
    for line in lines:
        span = range(line.first, line.last + 1)
        if covered.isdisjoint(span) and spoken_inside(words, line.first, line.last, start, end):
            pending = known is not None and not is_portuguese(language)
            rows.append({"first": line.first, "last": line.last, "strong": "",
                         "text": "" if pending else line.text}
                        | ({"pending": True} if pending else {}))  # fmt: skip
    rows.sort(key=lambda row: row["first"])
    return {"language": language, "hook": clip["hook"], "captions": rows, **posts(clip)}


def removed(
    rows: list[Row], words: list[Row], audio: Path, start: float, end: float
) -> list[tuple[float, float]]:
    """Falas que o usuário tirou, em segundos a partir de `start`, do silêncio ao silêncio."""
    out = {i for row in rows for i in row.get("cut", [])}
    if not out:
        return []
    timed = list(words)
    for row in rows:
        for i, (a, b) in zip(range(row["first"], row["last"] + 1), row.get("times") or [],
                             strict=False):  # fmt: skip
            timed[i] = {**words[i], "start": a, "end": b}
    result: list[tuple[float, float]] = []
    for i in sorted(out):
        if i - 1 in out:
            continue
        last = i
        while last + 1 in out:
            last += 1
        a, b = edges(audio, timed, i, last)
        a, b = max(a, start) - start, min(b, end) - start
        if b > a:
            result.append((round(a, 3), round(b, 3)))
    return result


def spoken_inside(words: list[Row], first: int, last: int, start: float, end: float) -> bool:
    """O meio de alguma palavra cai no corte? Encostar na borda não conta."""
    return any(start <= (w["start"] + w["end"]) / 2 <= end for w in words[first : last + 1])


def youtube_description(clip: Row) -> str:
    """Descrição como vai para o YouTube: com as hashtags no fim."""
    youtube = posts(clip)["youtube"]
    return "\n\n".join(x for x in (youtube["description"], " ".join(youtube["hashtags"])) if x)


def tiktok_text(clip: Row) -> str:
    """Texto como vai para o TikTok, que tem um campo só."""
    tiktok = posts(clip)["tiktok"]
    return " ".join(x for x in (tiktok["caption"], *tiktok["hashtags"]) if x)
