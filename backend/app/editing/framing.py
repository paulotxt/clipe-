"""Enquadramento 9:16. Uma câmera virtual parada, que só anda quando a pessoa sai do lugar."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt

from app.core import process
from app.core.media import Probe, ProgressSink
from app.render import frames

Image = npt.NDArray[np.uint8]
MODEL = Path(__file__).parents[1] / "render" / "models" / "yunet.onnx"
VERTICAL = 9 / 16
WIDTH = 640
FACES_PER_SECOND = 5
MIN_FACE = 0.035  # Largura mínima do rosto, em relação ao quadro.
CORNER_FACE = 0.07  # Rosto pequeno no canto: câmera de quem joga. Seguir perderia o jogo.
DEAD_ZONE = 0.22  # Parte da largura do recorte em que o rosto se move sem a câmera andar.


@dataclass
class Track:
    points: list[tuple[int, float, float]] = field(default_factory=list)  # quadro, x, largura

    @property
    def x(self) -> float:
        return float(np.median([p[1] for p in self.points]))

    @property
    def size(self) -> float:
        return float(np.median([p[2] for p in self.points]))


@cache
def _detector() -> Any:
    # Por buffer: o OpenCV não abre caminho com acento.
    data = np.fromfile(MODEL, np.uint8)
    empty = np.array([], np.uint8)
    return cv2.FaceDetectorYN.create("onnx", data, empty, (320, 320), 0.7, 0.3, 50)


def _faces(image: Image) -> list[tuple[float, float]]:
    """Centro e largura de cada rosto, de 0 a 1."""
    height, width = image.shape[:2]
    detector = _detector()
    detector.setInputSize((width, height))
    _, found = detector.detect(image)
    if found is None:
        return []
    return [((f[0] + f[2] / 2) / width, f[2] / width) for f in found if f[2] / width >= MIN_FACE]


def shots(
    source: Path,
    info: Probe,
    start: float,
    count: int,
    rate: Fraction,
    ctx: ProgressSink,
    samples: tuple[int, list[Image]] | None = None,
) -> list[dict[str, Any]]:
    """Tomadas e o enquadramento de cada uma, em quadros a partir de `start`.

    `samples`: de quantos em quantos quadros guardar uma imagem, e onde.
    """
    width, height = frames.display_size(info)
    if VERTICAL / (width / height) >= 0.97:  # Já é vertical: não há o que enquadrar.
        return [{"from": 0, "to": count, "mode": "crop", "path": [[0, 0.5]]}]
    cuts, faces = _scan(source, start, count, rate, width / height, ctx, samples)
    limits = [0, *cuts, count]
    result: list[dict[str, Any]] = []
    for a, b in zip(limits, limits[1:], strict=False):
        seen = {n: found for n, found in faces.items() if a <= n < b}
        path = _frame_shot(seen, a, b, VERTICAL / (width / height), float(rate))
        if path is None and result and b - a < 1.5 * rate:
            path = [[a, result[-1]["path"][-1][1]]] if result[-1]["mode"] == "crop" else None
        shot = {"from": a, "to": b, "mode": "crop" if path else "blur"}
        result.append(shot | ({"path": path} if path else {}))
    return _steady(result)


def _steady(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rosto em menos da metade do corte: tudo desfocado, para não ficar alternando de formato."""
    close = sum(s["to"] - s["from"] for s in shots if s["mode"] == "crop")
    if 2 * close >= shots[-1]["to"]:
        return shots
    return [{"from": 0, "to": shots[-1]["to"], "mode": "blur"}]


def _scan(
    source: Path,
    start: float,
    count: int,
    rate: Fraction,
    aspect: float,
    ctx: ProgressSink,
    samples: tuple[int, list[Image]] | None = None,
) -> tuple[list[int], dict[int, list[tuple[float, float]]]]:
    height = max(round(WIDTH / aspect / 2) * 2, 2)
    every = max(round(rate / FACES_PER_SECOND), 1)
    faces: dict[int, list[tuple[float, float]]] = {}
    change = [0.0]
    before: npt.NDArray[np.int16] | None = None
    for n, image in enumerate(_read(source, start, count, rate, height, ctx)):
        if samples and n % samples[0] == 0:
            samples[1].append(image.copy())
        small = cv2.resize(image, (64, 36), interpolation=cv2.INTER_AREA).astype(np.int16)
        if before is not None:
            change.append(float(np.abs(small - before).mean()))
        before = small
        if n % every == 0 or change[-1] > 10:  # O primeiro quadro da tomada também conta.
            faces[n] = _faces(image)
        ctx.progress(n / count, "Procurando rostos")
    return _cuts(change), faces


def _read(
    source: Path, start: float, count: int, rate: Fraction, height: int, ctx: ProgressSink
) -> Iterator[Image]:
    chain = f"{frames.grid(rate)},scale={WIDTH}:{height}:flags=area,format=bgr24"
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        *frames.open_args(source, start, float(count / rate)),
    ]
    args += ["-map", "0:v:0", "-an", "-vf", chain, "-frames:v", str(count), "-f", "rawvideo", "-"]
    for raw in process.chunks(args, WIDTH * height * 3, ctx.check_cancel):
        yield np.frombuffer(raw, np.uint8).reshape(height, WIDTH, 3)


def _cuts(change: list[float]) -> list[int]:
    """Troca de câmera: um salto isolado, muito acima do movimento em volta."""
    found: list[int] = []
    for n in range(1, len(change)):
        around = change[max(n - 6, 1) : n] + change[n + 1 : n + 7]
        if change[n] > 12 and change[n] > 3 * (float(np.median(around)) if around else 0):
            if not found or n - found[-1] > 3:
                found.append(n)
    return found


def _tracks(samples: dict[int, list[tuple[float, float]]]) -> list[Track]:
    tracks: list[Track] = []
    alone: Track | None = None  # Um rosto só antes e agora: é a mesma pessoa, mesmo longe.
    for n in sorted(samples):
        if alone and len(samples[n]) == 1:
            alone.points.append((n, *samples[n][0]))
            continue
        free = list(tracks)
        for x, size in sorted(samples[n], key=lambda f: -f[1]):
            near = min(free, key=lambda t: abs(t.points[-1][1] - x), default=None)
            if near and abs(near.points[-1][1] - x) < max(1.5 * size, 0.08):
                free.remove(near)
            else:
                near = Track()
                tracks.append(near)
            near.points.append((n, x, size))
            alone = near if len(samples[n]) == 1 else None
    return tracks


def _frame_shot(
    samples: dict[int, list[tuple[float, float]]], a: int, b: int, crop: float, fps: float
) -> list[list[float]] | None:
    """Caminho do centro do recorte, ou None para mostrar o quadro inteiro."""
    seen = [t for t in _tracks(samples) if len(t.points) >= 0.35 * len(samples)]
    if not seen:
        return None
    biggest = max(t.size for t in seen)
    main = [t for t in seen if t.size >= 0.55 * biggest]
    if len(main) == 1:
        track = main[0]
        if track.size < CORNER_FACE and not 0.25 < track.x < 0.75:
            return None
        return _follow(track, a, b, crop, fps)
    left = min(t.x - t.size * 0.7 for t in main)
    right = max(t.x + t.size * 0.7 for t in main)
    return [[a, _inside((left + right) / 2, crop)]] if right - left <= crop else None


def _inside(x: float, crop: float) -> float:
    return round(min(max(x, crop / 2), 1 - crop / 2), 4)


def _follow(track: Track, a: int, b: int, crop: float, fps: float) -> list[list[float]]:
    at = np.array([p[0] for p in track.points])
    raw = np.array([p[1] for p in track.points])
    xs = np.array([np.median(raw[max(i - 2, 0) : i + 3]) for i in range(len(raw))])
    zone = DEAD_ZONE * crop
    middle = float((np.percentile(xs, 5) + np.percentile(xs, 95)) / 2)
    if np.percentile(np.abs(xs - middle), 95) <= zone:
        return [[a, _inside(middle, crop)]]

    camera = float(np.median(xs[at < a + fps])) if (at < a + fps).any() else float(xs[0])
    path = [[float(a), _inside(camera, crop)]]
    busy = a
    for i, n in enumerate(at):
        ahead = xs[(at >= n) & (at < n + 1.5 * fps)]
        soon = xs[(at >= n) & (at <= n + 0.4 * fps)]
        if n < busy or np.abs(soon - camera).min() <= zone or i == len(at) - 1:
            continue
        goal = float(np.median(ahead))
        length = min(max(abs(goal - camera) / crop, 0.5), 1.2) * fps
        here, there = path[-1][1], _inside(goal, crop)
        for step in range(9):  # Sai e chega devagar.
            k = step / 8
            path.append(
                [round(n + k * length, 2), round(here + (there - here) * k * k * (3 - 2 * k), 5)]
            )
        camera, busy = goal, int(n + length)
    return [p for p in path if p[0] < b]
