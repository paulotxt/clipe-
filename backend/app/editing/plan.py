"""Plano de edição: o corte é este JSON. O vídeo sai dele, e editar é mudar o plano."""

import hashlib
import json
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import Any

from app.core.errors import ClipperError
from app.core.media import Probe, ProgressSink
from app.editing import camera, silence
from app.render import frames

VERSION = 3  # A 2 trouxe estilo, legenda e gancho; a 3, tela dividida e fala tirada.
MIN_PIECE = 0.25  # Um pedaço menor que isto entre duas pausas viraria um piscar.


def build(
    source: Path,
    source_sha256: str,
    info: Probe,
    audio: Path,
    words: list[dict[str, Any]],
    start: float,
    end: float,
    layout: str,
    ctx: ProgressSink,
    removed: list[tuple[float, float]] | None = None,
    play: bool = False,
) -> dict[str, Any]:
    """`play`: jogada sem fala. As pausas ficam, e o automático nunca corta o jogo fora."""
    rate = frames.choose_rate(info.fps)
    if start >= info.duration:
        raise ClipperError("clip_out_of_range", "Este corte começa depois do fim do vídeo.")
    count = max(int((min(end, info.duration) - start) * rate), 1)
    inside = [w for w in words if w["end"] > start and w["start"] < end]
    removed = removed or []
    quiet = [] if play else silence.find(audio, inside, start, end)
    keep = _keep(_union([*quiet, *removed]), count, rate)
    if layout == "auto" and not play:
        shots = camera.automatic(source, info, start, count, rate, ctx)
    elif layout in ("auto", "camera"):
        shots = camera.shots(source, info, start, count, rate, ctx)
    elif layout == "center":
        shots = [{"from": 0, "to": count, "mode": "crop", "path": [[0, 0.5]]}]
    else:
        shots = [{"from": 0, "to": count, "mode": "blur"}]
    return {
        "version": VERSION,
        "source_sha256": source_sha256,
        "start": start,
        "end": end,
        "fps": str(rate),
        "frames": count,
        "removed": [list(cut) for cut in removed],  # Falas tiradas pelo usuário, em segundos.
        "keep": keep,  # Quadros [de, até) contados a partir de `start`.
        "layout": layout,
        "shots": shots,
        "loudness_lufs": -14,
    }


def _union(cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Pausa e fala tirada podem se encostar ou se sobrepor."""
    result: list[tuple[float, float]] = []
    for a, b in sorted(cuts):
        if result and a <= result[-1][1]:
            result[-1] = (result[-1][0], max(b, result[-1][1]))
        else:
            result.append((a, b))
    return result


def digest(plan: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def _keep(cuts: list[tuple[float, float]], count: int, rate: Fraction) -> list[list[int]]:
    """Tudo na grade de quadros: som e imagem saem com a mesma duração em cada pedaço."""
    keep, position = [], 0
    for a, b in cuts:
        first, last = min(-int(-a * rate // 1), count), min(int(b * rate), count)
        if last <= first:
            continue
        if first - position >= MIN_PIECE * rate:
            keep.append([position, first])
        elif position:
            first = position  # Pedaço curto demais: fica junto com a pausa anterior.
        position = last
    if count - position >= MIN_PIECE * rate or not keep:
        keep.append([position, count])
    return keep


def clock(keep: list[list[int]], rate: Fraction) -> Callable[[int], float]:
    """Troca o quadro do original pelo segundo do vídeo depois de tirar as pausas."""

    def move(frame: int) -> float:
        before = 0
        for a, b in keep:
            if frame <= b:
                return float((before + max(frame - a, 0)) / rate)
            before += b - a
        return float(before / rate)

    return move


def pieces(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Cruza o que fica com as tomadas: cada pedaço tem um enquadramento só."""
    result = []
    for a, b in plan["keep"]:
        for shot in plan["shots"]:
            first, last = max(a, shot["from"]), min(b, shot["to"])
            if first < last:
                result.append({**shot, "from": first, "to": last})
    return result
