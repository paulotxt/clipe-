"""Transcrição por blocos. Cada bloco pronto é gravado, então uma queda perde no máximo um bloco."""

import hashlib
import json
import os
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from app.core.files import read_json, write_json
from app.core.media import SAMPLE_RATE, ProgressSink

Audio = npt.NDArray[np.float32]
STEP_VERSION = 1  # Aumente ao mudar algo que altere o resultado: invalida o cache.
BLOCK_SECONDS = 120
CUT_SEARCH_SECONDS = 25
PARAMS: dict[str, Any] = {
    "beam_size": 1,
    "vad_filter": False,  # Feito em WhisperEngine.transcribe.
    "word_timestamps": True,
    "condition_on_previous_text": False,
}


class Engine(Protocol):
    name: str

    def detect_language(self, samples: Iterator[Audio]) -> str | None: ...

    def transcribe(self, audio: Audio, language: str | None) -> Iterator[dict[str, Any]]:
        """Segmentos com `text` e `words` (text, start, end, probability), em segundos do bloco."""


def choose_model(override: str | None) -> str:
    if override:
        return override
    import ctranslate2

    return "large-v3-turbo" if ctranslate2.get_cuda_device_count() else "small"


def better_model(name: str) -> str | None:
    """Modelo para ouvir de novo só os trechos escolhidos: lento demais para o vídeo inteiro."""
    return "medium" if name in ("tiny", "base", "small") else None


def is_downloaded(name: str) -> bool:
    """A segunda escuta é um extra: não vale baixar 1,5 GB sem o usuário pedir."""
    from faster_whisper.utils import download_model

    try:
        download_model(name, local_files_only=True)
    except Exception:  # A biblioteca não tem erro próprio para "não está no disco".
        return False
    return True


class WhisperEngine:
    def __init__(self, name: str) -> None:
        import ctranslate2
        from faster_whisper import WhisperModel

        cuda = ctranslate2.get_cuda_device_count() > 0
        kwargs: dict[str, Any] = {
            "device": "cuda" if cuda else "cpu",
            "compute_type": "float16" if cuda else "int8",
            "cpu_threads": max(1, (os.cpu_count() or 2) // 2),
        }
        self.name = name
        try:
            self._model = WhisperModel(name, local_files_only=True, **kwargs)
        except Exception:  # Modelo ainda não baixado: a biblioteca não tem erro próprio para isso.
            self._model = WhisperModel(name, **kwargs)

    def detect_language(self, samples: Iterator[Audio]) -> str | None:
        from faster_whisper.vad import get_speech_timestamps

        totals: dict[str, float] = {}
        used = 0
        for audio in samples:
            if not get_speech_timestamps(audio):
                continue
            for language, probability in self._model.detect_language(audio)[2]:
                totals[language] = totals.get(language, 0.0) + probability
            used += 1
            if used == 3:
                break
        return max(totals, key=lambda k: totals[k]) if totals else None

    def transcribe(self, audio: Audio, language: str | None) -> Iterator[dict[str, Any]]:
        """Transcreve cada trecho de fala separado.

        O `vad_filter` da biblioteca cola os trechos e às vezes devolve a primeira palavra de um
        no fim do anterior, dezenas de segundos antes. Em trechos separados isso não acontece.
        """
        from faster_whisper.vad import get_speech_timestamps

        for speech in get_speech_timestamps(audio):  # Separados por 2 s ou mais sem fala.
            offset = speech["start"] / SAMPLE_RATE
            piece = audio[speech["start"] : speech["end"]]
            segments, _ = self._model.transcribe(piece, language=language, **PARAMS)
            for segment in segments:
                yield {
                    "text": segment.text.strip(),
                    "words": [
                        {
                            "text": w.word.strip(),
                            "start": float(w.start) + offset,
                            "end": float(w.end) + offset,
                            "probability": round(float(w.probability), 3),
                        }
                        for w in segment.words or []
                        if w.word.strip()
                    ],
                }


def cache_key(source_sha256: str, model: str, language: str | None) -> str:
    data = [source_sha256, model, language or "auto", STEP_VERSION, BLOCK_SECONDS, PARAMS]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _read(wav: wave.Wave_read, start: int, count: int) -> Audio:
    wav.setpos(min(start, wav.getnframes()))
    raw = np.frombuffer(wav.readframes(count), dtype=np.int16)
    return raw.astype(np.float32) / np.float32(32768)


def plan_blocks(wav: wave.Wave_read) -> list[tuple[int, int]]:
    """Corta perto de 2 minutos, sempre no ponto mais silencioso, para não partir palavra."""
    total = wav.getnframes()
    size, search = BLOCK_SECONDS * SAMPLE_RATE, CUT_SEARCH_SECONDS * SAMPLE_RATE
    window = SAMPLE_RATE // 10
    blocks: list[tuple[int, int]] = []
    start = 0
    while total - start > size + search:
        begin = start + size - search
        frames = _read(wav, begin, 2 * search).reshape(-1, window)
        energy = np.convolve(np.square(frames).mean(axis=1), np.ones(5), mode="valid")
        cut = begin + (int(energy.argmin()) + 2) * window + window // 2
        blocks.append((start, cut))
        start = cut
    blocks.append((start, total))
    return blocks


def transcribe_file(
    audio_path: Path, parts_dir: Path, engine: Engine, language: str | None, ctx: ProgressSink
) -> dict[str, Any]:
    with wave.open(str(audio_path), "rb") as wav:
        total = wav.getnframes()
        duration = total / SAMPLE_RATE
        blocks = plan_blocks(wav)

        saved = read_json(parts_dir / "language.json")
        if saved is None:
            window = 30 * SAMPLE_RATE
            starts = [int(max(0, total - window) * i / 11) for i in (2, 6, 9, 0, 4, 8, 1, 5, 10)]
            ctx.progress(0, "Identificando o idioma")
            found = language or engine.detect_language(_read(wav, s, window) for s in starts)
            saved = {"language": found}
            write_json(parts_dir / "language.json", saved)
        language = saved["language"]

        parts: list[dict[str, Any]] = []
        for index, (start, end) in enumerate(blocks):
            path = parts_dir / f"{index:04d}.json"
            part = read_json(path)
            if part is None or (part["start"], part["end"]) != (start, end):
                segments = []
                ctx.progress(start / total, _message(start, total))
                for segment in engine.transcribe(_read(wav, start, end - start), language):
                    segments.append(segment)
                    reached = segment["words"][-1]["end"] * SAMPLE_RATE if segment["words"] else 0
                    ctx.progress((start + reached) / total, _message(start + reached, total))
                part = {"start": start, "end": end, "segments": segments}
                write_json(path, part)
                ctx.milestone()
            parts.append(part)
    return {
        "version": STEP_VERSION,
        "language": language,
        "model": engine.name,
        "duration": round(duration, 3),
        "segments": _merge(parts, duration),
    }


def listen_again(
    audio_path: Path, start: float, end: float, folder: Path, engine: Engine, language: str | None
) -> dict[str, Any]:
    """Texto e palavras do trecho pelo modelo melhor. Guardado: a retomada não ouve de novo."""
    path = folder / f"{engine.name}-{start:.3f}-{end:.3f}.json"
    saved = read_json(path)
    if not isinstance(saved, dict) or "words" not in saved:
        with wave.open(str(audio_path), "rb") as wav:
            first = round(start * SAMPLE_RATE)
            audio = _read(wav, first, round(end * SAMPLE_RATE) - first)
        segments = list(engine.transcribe(audio, language))
        saved = {
            "text": " ".join(s["text"] for s in segments),
            "words": [
                {"text": w["text"], "start": w["start"] + start, "end": w["end"] + start}
                for s in segments
                for w in s["words"]
            ],
        }
        write_json(path, saved)
    return saved


def _message(done: float, total: int) -> str:
    return f"Transcrevendo: {done / SAMPLE_RATE / 60:.0f} de {total / SAMPLE_RATE / 60:.0f} min"


def _merge(parts: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    """Soma o início de cada bloco e numera os segmentos. Os tempos nunca voltam atrás."""
    result: list[dict[str, Any]] = []
    previous = 0.0
    for part in parts:
        offset = part["start"] / SAMPLE_RATE
        for segment in part["segments"]:
            words = []
            for word in segment["words"]:
                start = min(max(word["start"] + offset, previous), duration)
                end = min(max(word["end"] + offset, start), duration)
                previous = end
                words.append({**word, "start": round(start, 3), "end": round(end, 3)})
            if words:
                result.append(
                    {
                        "id": len(result) + 1,
                        "start": words[0]["start"],
                        "end": words[-1]["end"],
                        "text": segment["text"],
                        "words": words,
                    }
                )
    return result
