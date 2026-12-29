"""Jogo com câmera: acha a câmera de quem joga e divide a tela, com ela em cima do jogo."""

from fractions import Fraction
from itertools import product
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt

from app.core.media import Probe, ProgressSink
from app.editing import framing
from app.render import frames

SAMPLES = 24
WIDE = 1.2  # Só imagem deitada tem o que dividir.
EDGE = 4  # Diferença entre pixels vizinhos que conta como borda. Em jogo escuro ela é fraca.
LASTING = 0.6  # A borda da câmera continua no lugar enquanto o jogo se mexe.
COVERED = 0.7  # Parte de cada lado do retângulo que precisa ter borda.
NEAR = 0.03  # Câmera a esta distância da beira do quadro tem borda própria, com um fio de jogo.
MARGIN = 2 / framing.WIDTH  # Folga na emenda: nem a moldura nem um fio do outro lado aparecem.
PANEL = (0.30, 0.45)  # Parte da altura que a câmera pode ocupar.
Box = tuple[float, float, float, float]  # Esquerda, topo, direita e base, de 0 a 1.


def shots(
    source: Path, info: Probe, start: float, count: int, rate: Fraction, ctx: ProgressSink
) -> list[dict[str, Any]]:
    """Uma tomada só, com a tela dividida. Sem câmera clara, a imagem aparece inteira."""
    width, height = frames.display_size(info)
    images = []
    if width / height > WIDE:
        rows = max(round(framing.WIDTH * height / width / 2) * 2, 2)
        every = max(count // SAMPLES, 1)
        for n, image in enumerate(framing._read(source, start, count, rate, rows, ctx)):
            if n % every == 0:
                images.append(image.copy())
            ctx.progress(n / count, "Procurando a câmera de quem joga")
    return divided(images, info, count) or [{"from": 0, "to": count, "mode": "blur"}]


def automatic(
    source: Path, info: Probe, start: float, count: int, rate: Fraction, ctx: ProgressSink
) -> list[dict[str, Any]]:
    """Com câmera na tela, divide. Sem ela, segue o rosto. Lê o vídeo uma vez só."""
    images: list[framing.Image] = []
    every = max(count // SAMPLES, 1)
    followed = framing.shots(source, info, start, count, rate, ctx, (every, images))
    return divided(images, info, count) or followed


def divided(images: list[framing.Image], info: Probe, count: int) -> list[dict[str, Any]] | None:
    width, height = frames.display_size(info)
    found = find(images) if width / height > WIDE else None
    if found is None:
        return None
    return [{"from": 0, "to": count, "mode": "camera", **split(*found, width / height)}]


def find(images: list[framing.Image]) -> tuple[Box, float, float] | None:
    """Retângulo da câmera e centro do rosto. Fundo parado também tem bordas, mas não um lado."""
    seen = []
    for image in images:
        height, width = image.shape[:2]
        framing._detector().setInputSize((width, height))
        _, faces = framing._detector().detect(image)
        if faces is not None:
            face = max(faces, key=lambda f: f[2])
            if face[2] / width >= framing.MIN_FACE:
                seen.append(face[:4])
    if len(images) < 4 or len(seen) < len(images) / 3:
        return None
    x, y, w, h = np.median(np.array(seen), axis=0)
    gray = [cv2.cvtColor(i, cv2.COLOR_BGR2GRAY).astype(np.int16) for i in images]
    height, width = gray[0].shape
    # Linha entre os pixels n-1 e n que aparece na maioria dos quadros.
    down = np.mean([np.abs(np.diff(g, axis=1)) > EDGE for g in gray], axis=0) >= LASTING
    across = np.mean([np.abs(np.diff(g, axis=0)) > EDGE for g in gray], axis=0) >= LASTING
    columns = np.cumsum(np.pad(_thick(down, 1), ((1, 0), (1, 0))), axis=0)
    lines = np.cumsum(np.pad(_thick(across, 0), ((1, 0), (1, 0))), axis=1)

    # Os lados mais prováveis perto do rosto; a borda do próprio quadro também serve.
    top, base = max(int(y), 0), min(int(y + h), height)
    left, right = max(int(x), 0), min(int(x + w), width)
    vertical = columns[base] - columns[top]
    horizontal = lines[:, right] - lines[:, left]
    best: tuple[float, float, tuple[int, int, int, int]] | None = None
    for a, c in product(_best(vertical, 0, left), _best(vertical, right, width)):
        for b, d in product(_best(horizontal, 0, top), _best(horizontal, base, height)):
            wide, tall = c - a, d - b
            if not (0.02 < wide * tall / (width * height) < 0.3 and 0.6 < wide / tall < 2.4):
                continue
            sides = [
                *(
                    (columns[d, side] - columns[b, side]) / tall
                    for side in (a, c)
                    if 0 < side < width
                ),
                *((lines[side, c] - lines[side, a]) / wide for side in (b, d) if 0 < side < height),
            ]
            if not sides or min(sides) < COVERED:
                continue
            score = (round(float(min(sides)), 1), wide * tall)
            if best is None or score > best[:2]:
                best = (*score, (a, b, c, d))
    if best is None:
        return None
    a, b, c, d = best[2]
    slack = round(NEAR * width)
    a = _nearest(columns[d] - columns[b], range(1, slack), d - b) or a if a == 0 else a
    if c == width:
        c = _nearest(columns[d] - columns[b], range(width - slack, width), d - b) or c
    b = _nearest(lines[:, c] - lines[:, a], range(1, slack), c - a) or b if b == 0 else b
    if d == height:
        d = _nearest(lines[:, c] - lines[:, a], range(height - slack, height), c - a) or d
    box = (a / width, b / height, c / width, d / height)
    return box, float(x + w / 2) / width, float(y + h / 2) / height


def _thick(mask: npt.NDArray[np.bool_], axis: int) -> npt.NDArray[np.int32]:
    """A redução da imagem espalha a borda por até dois pixels."""
    near = mask | np.roll(mask, 1, axis) | np.roll(mask, -1, axis)
    return near.astype(np.int32)


def _nearest(strength: npt.NDArray[Any], places: range, length: int) -> int | None:
    """A borda mais forte entre `places`, se cobrir o lado todo do retângulo."""
    place = max(places, key=lambda n: int(strength[n]))
    return place if strength[place] >= COVERED * length else None


def _best(strength: npt.NDArray[Any], low: int, high: int) -> list[int]:
    """Posições com mais borda entre `low` e `high`, e a borda do quadro."""
    inside = [n for n in range(max(low, 1), high) if strength[n] > 0]
    strong = sorted(inside, key=lambda n: -int(strength[n]))[:24]
    return [*strong, 0 if low == 0 else high]


def split(box: Box, face_x: float, face_y: float, aspect: float) -> dict[str, Any]:
    """Recortes da câmera e do jogo que enchem a tela, e a altura da câmera."""
    a, c = box[0] and box[0] + MARGIN, box[2] if box[2] == 1 else box[2] - MARGIN
    b, d = box[1] and box[1] + MARGIN * aspect, box[3] if box[3] == 1 else box[3] - MARGIN * aspect
    shape = (c - a) / (d - b) * aspect
    panel = min(max(framing.VERTICAL / shape, PANEL[0]), PANEL[1])
    wanted = framing.VERTICAL / panel  # Proporção do espaço da câmera.
    if shape > wanted:
        wide = (d - b) * wanted / aspect
        a = min(max(face_x - wide / 2, a), c - wide)
        c = a + wide
    else:
        tall = (c - a) * aspect / wanted
        b = min(max(face_y - tall / 2, b), d - tall)
        d = b + tall
    wide = min(framing.VERTICAL / (1 - panel) / aspect, 1.0)
    # O jogo fica no meio, a não ser que a câmera entre de novo nele.
    left = (1 - wide) / 2
    if box[2] < 0.5:
        left = min(max(left, box[2] + MARGIN), 1 - wide)
    elif box[0] > 0.5:
        left = max(min(left, box[0] - MARGIN - wide), 0.0)
    return {
        "panel": round(panel, 4),
        "camera": [round(v, 4) for v in (a, b, c, d)],
        "game": [round(left, 4), round(left + wide, 4)],
    }
