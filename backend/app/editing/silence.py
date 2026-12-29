"""Pausas que podem sair. O áudio e a transcrição precisam concordar que ali não há fala."""

import wave
from pathlib import Path
from typing import Any

import numpy as np

MIN_PAUSE = 0.6
TAIL, HEAD = 0.2, 0.12  # Folga depois da última sílaba e antes da próxima.
STEP = 0.02


def find(
    audio: Path, words: list[dict[str, Any]], start: float, end: float
) -> list[tuple[float, float]]:
    """Trechos a remover, em segundos a partir de `start`."""
    with wave.open(str(audio), "rb") as wav:
        rate = wav.getframerate()
        wav.setpos(min(int(start * rate), wav.getnframes()))
        raw = np.frombuffer(wav.readframes(int((end - start) * rate)), np.int16)
    size = int(rate * STEP)
    if len(raw) < size * 50:
        return []
    blocks = raw[: len(raw) // size * size].astype(np.float64).reshape(-1, size) / 32768
    level = 10 * np.log10((blocks**2).mean(axis=1) + 1e-9)
    noise, speech = np.percentile(level, 10), np.percentile(level, 95)
    if speech - noise < 15:  # Música, jogo ou ruído contínuo: não há silêncio de verdade.
        return []
    quiet = level < noise + 0.35 * (speech - noise)
    for word in words:
        first = int((word["start"] - start) / STEP)
        last = int(np.ceil((word["end"] - start) / STEP))
        quiet[max(first, 0) : max(last, 0)] = False

    cuts = []
    edges = np.flatnonzero(np.diff(np.concatenate([[0], quiet.astype(np.int8), [0]])))
    for a, b in edges.reshape(-1, 2) * STEP:
        if b - a >= MIN_PAUSE:
            cuts.append((float(a + TAIL), float(b - HEAD)))
    return cuts
