"""Leitura de vídeo com ffprobe e extração de áudio com FFmpeg."""

import json
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.core import process
from app.core.errors import ClipperError
from app.core.files import atomic_path

SAMPLE_RATE = 16000
# Só arquivo local e só contêineres de vídeo: uma playlist disfarçada abriria outros endereços.
SAFE_INPUT = [
    "-protocol_whitelist", "file",
    "-format_whitelist", "mov,mp4,matroska,webm,mpegts,mpeg,avi,flv,asf,mxf",
]  # fmt: skip


class ProgressSink(Protocol):
    def progress(self, fraction: float, message: str) -> None: ...
    def check_cancel(self) -> None: ...
    def milestone(self) -> None:
        """Trabalho salvo: uma queda depois daqui não conta como falha repetida."""


@dataclass(frozen=True)
class Probe:
    duration: float
    width: int
    height: int
    fps: float
    rotation: int
    video_codec: str
    audio_channels: int
    audio_end: float | None = None  # Fim do som declarado pelo arquivo; None se ele não informa.
    sar: float = 1.0  # Proporção do pixel: 1 é quadrado.
    color_transfer: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rate(text: str) -> float:
    top, _, bottom = text.partition("/")
    try:
        return float(top) / float(bottom or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _seconds(value: Any) -> float | None:
    try:
        total = 0.0
        for part in str(value).split(":"):
            total = total * 60 + float(part)
        return total
    except ValueError:
        return None


def _audio_end(audio: dict[str, Any], container: dict[str, Any]) -> float | None:
    """MP4 e MOV informam na trilha; MKV, em uma etiqueta."""
    if (duration := _seconds(audio.get("duration"))) is not None:
        start = _seconds(audio.get("start_time")) or 0.0
        return start - (_seconds(container.get("start_time")) or 0.0) + duration
    return _seconds(audio.get("tags", {}).get("DURATION"))


def probe(path: Path) -> Probe:
    invalid = ClipperError(
        "invalid_video",
        "Este arquivo não é um vídeo que o Clipper consiga ler, ou está corrompido. "
        "Abra-o em um player para conferir e tente exportar de novo em MP4.",
        422,
    )
    try:
        out = process.run(
            ["ffprobe", "-v", "error", *SAFE_INPUT, "-show_format", "-show_streams",
             "-of", "json", str(path)],
            timeout=60,
        )  # fmt: skip
        data = json.loads(out)
    except (process.ProcessFailed, ValueError) as exc:
        raise invalid from exc
    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or 0)
    if video is None or duration <= 0:
        raise invalid
    if audio is None:
        raise ClipperError(
            "no_audio",
            "Este vídeo não tem áudio. O Clipper escolhe os cortes pela fala, "
            "então use uma versão com som.",
            422,
        )
    rotation = next(
        (int(d["rotation"]) for d in video.get("side_data_list", []) if "rotation" in d), 0
    )
    return Probe(
        duration=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=round(_rate(video.get("avg_frame_rate", "0")), 3),
        rotation=rotation,
        video_codec=str(video.get("codec_name", "")),
        audio_channels=int(audio.get("channels") or 1),
        audio_end=_audio_end(audio, data["format"]),
        sar=_rate(video.get("sample_aspect_ratio", "1:1").replace(":", "/")) or 1.0,
        color_transfer=str(video.get("color_transfer", "")),
    )


def is_inverted(path: Path, info: Probe, folder: Path, ctx: ProgressSink) -> bool:
    """Algumas câmeras gravam os dois canais com polaridade invertida, e a soma some com a voz."""
    if info.audio_channels != 2:
        return False
    for position in (0.1, 0.5, 0.8):
        with atomic_path(folder / "amostra.raw") as tmp:
            args = ["ffmpeg", "-nostdin", "-y", "-v", "error", *SAFE_INPUT]
            args += ["-ss", f"{info.duration * position:.2f}", "-t", "20", "-i", str(path)]
            args += ["-map", "0:a:0", "-ar", "8000", "-f", "f32le", str(tmp)]
            try:
                process.run(args, check_cancel=ctx.check_cancel, timeout=120)
            except process.ProcessFailed:
                tmp.write_bytes(b"")  # Se o arquivo for ruim, a extração logo abaixo avisa.
            samples = np.fromfile(tmp, dtype=np.float32)
        (folder / "amostra.raw").unlink(missing_ok=True)
        pairs = samples[: len(samples) // 2 * 2].reshape(-1, 2)
        if not len(pairs):
            continue
        left, right = pairs[:, 0], pairs[:, 1]
        loud = float(np.sqrt(np.mean(np.square(left))))
        if loud < 1e-3:
            continue
        mixed = float(np.sqrt(np.mean(np.square((left + right) / 2))))
        return mixed < 0.3 * loud
    return False


def extract_audio(source: Path, target: Path, info: Probe, ctx: ProgressSink) -> None:
    """WAV mono de 16 kHz alinhado ao vídeo: se o som começa depois, o início vira silêncio."""

    def on_line(line: str) -> None:
        key, _, value = line.partition("=")
        if key == "out_time_us" and value.isdigit():
            ctx.progress(int(value) / 1e6 / info.duration, "Extraindo o áudio")

    inverted = is_inverted(source, info, target.parent, ctx)
    chain = "pan=mono|c0=0.5*c0-0.5*c1," if inverted else ""
    chain += "aresample=16000:async=1:first_pts=0"
    with atomic_path(target) as tmp:
        try:
            process.run(
                ["ffmpeg", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1", *SAFE_INPUT,
                 "-i", str(source), "-map", "0:a:0", "-vn", "-af", chain, "-ac", "1",
                 "-c:a", "pcm_s16le", "-rf64", "auto", "-f", "wav", str(tmp)],
                check_cancel=ctx.check_cancel, on_line=on_line,
            )  # fmt: skip
        except process.ProcessFailed as exc:
            raise ClipperError(
                "audio_failed",
                "Não consegui extrair o áudio. O arquivo pode estar corrompido ou o disco, cheio.",
            ) from exc
        with wave.open(str(tmp), "rb") as wav:
            extracted = wav.getnframes() / SAMPLE_RATE
    if info.audio_end and extracted < info.audio_end - max(3.0, info.audio_end * 0.01):
        target.unlink(missing_ok=True)
        raise ClipperError(
            "incomplete_video",
            f"O vídeo está incompleto: só consegui ler {extracted / 60:.1f} de "
            f"{info.audio_end / 60:.1f} minutos de som. Copie ou exporte o arquivo de novo.",
            422,
        )
