"""Frases numeradas. A IA só conhece estes números; os tempos ficam aqui."""

import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

PAUSE = 0.9
MAX_WORDS = 22
MIN_WORDS = 6


@dataclass(frozen=True)
class Line:
    id: int
    first: int  # Posição da primeira e da última palavra na lista completa.
    last: int
    start: float
    end: float
    text: str


def all_words(transcript: dict[str, Any]) -> list[dict[str, Any]]:
    return [word for segment in transcript["segments"] for word in segment["words"]]


def build(words: list[dict[str, Any]]) -> list[Line]:
    """Os segmentos da transcrição quebram no meio da frase; aqui vale pontuação ou pausa."""
    lines: list[Line] = []
    first = 0
    for i, word in enumerate(words):
        ends = word["text"].rstrip("\"'”»)").endswith((".", "?", "!", "…"))
        if i == len(words) - 1 or ends or words[i + 1]["start"] - word["end"] >= PAUSE:
            for a, b in _shorten(words, first, i):
                text = " ".join(w["text"].strip() for w in words[a : b + 1])
                lines.append(Line(len(lines) + 1, a, b, words[a]["start"], words[b]["end"], text))
            first = i + 1
    return lines


def _shorten(words: list[dict[str, Any]], first: int, last: int) -> list[tuple[int, int]]:
    """Fala corrida quase não recebe pontuação: divide na maior pausa ou vírgula."""
    if last - first < MAX_WORDS:
        return [(first, last)]

    def strength(i: int) -> float:
        comma = 0.3 if words[i]["text"].endswith((",", ";", ":")) else 0.0
        return float(words[i + 1]["start"] - words[i]["end"]) + comma

    cut = max(range(first + MIN_WORDS - 1, last - MIN_WORDS + 1), key=strength)
    return _shorten(words, first, cut) + _shorten(words, cut + 1, last)


def _quietest(wav: wave.Wave_read, low: float, high: float) -> float:
    rate = wav.getframerate()
    step = rate // 100
    begin = max(int(low * rate), 0)
    wav.setpos(min(begin, wav.getnframes()))
    raw = np.frombuffer(wav.readframes(max(int((high - low) * rate), 0)), np.int16)
    if len(raw) < 3 * step:
        return (low + high) / 2
    blocks = raw[: len(raw) // step * step].astype(np.float64).reshape(-1, step)
    power = np.convolve((blocks**2).mean(axis=1), np.ones(3) / 3, mode="valid")
    return (begin + (int(np.argmin(power)) + 1.5) * step) / rate


def edges(audio: Path, words: list[dict[str, Any]], first: int, last: int) -> tuple[float, float]:
    """Corta no ponto mais silencioso perto da borda, sem invadir a palavra vizinha.

    O tempo da transcrição erra pouco mais de 0,1 s, quase sempre para mais cedo.
    """
    head, tail = words[first], words[last]
    before = words[first - 1]["end"] if first else 0.0
    with wave.open(str(audio), "rb") as wav:
        total = wav.getnframes() / wav.getframerate()
        after = words[last + 1]["start"] if last + 1 < len(words) else total
        low = max(min(before, head["start"]), head["start"] - 0.3)
        high = min(head["start"] + 0.12, (head["start"] + head["end"]) / 2)
        start = _quietest(wav, low, high)
        low = max(tail["end"] - 0.02, (tail["start"] + tail["end"]) / 2)
        high = min(max(after + 0.12, low), tail["end"] + 0.5, total)
        end = _quietest(wav, low, high) if high > low else total
    return round(start, 3), round(end, 3)
