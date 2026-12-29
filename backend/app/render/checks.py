"""Confere o vídeo pronto: tela preta, silêncio e som baixo. Avisa, não conserta nem bloqueia."""

from pathlib import Path

from app.core import process
from app.core.media import ProgressSink
from app.render.exporter import loudness

BLACK, SILENCE = 0.5, 2.0  # Segundos a partir dos quais vale avisar.
QUIET = 4.0  # LUFS abaixo do alvo.


def warnings(path: Path, seconds: float, target_lufs: float, ctx: ProgressSink) -> list[str]:
    # O blackdetect marca todo quadro preto: a duração mínima dele só vale para o log.
    # Limiar baixo: jogo escuro não é tela preta.
    dark = _spans(path, "v", "scale=160:-2,blackdetect=pic_th=0.9:pix_th=0.03",
                  "black", seconds, ctx)  # fmt: skip
    black = [(a, b) for a, b in dark if b - a >= BLACK - 0.001]  # Os tempos vêm arredondados.
    silent = _spans(path, "a", f"silencedetect=n=-50dB:d={SILENCE}", "silence", seconds, ctx)
    found = [f"Tela preta de {_clock(a)} a {_clock(b)}." for a, b in black]
    found += [f"Sem som de {_clock(a)} a {_clock(b)}." for a, b in silent]
    mute = sum(b - a for a, b in silent) > seconds * 0.9
    if not mute and loudness(path, ctx) < target_lufs - QUIET:
        found.append("O som ficou baixo: o original foi gravado com volume muito baixo.")
    return found


def _spans(
    path: Path, stream: str, chain: str, name: str, seconds: float, ctx: ProgressSink
) -> list[tuple[float, float]]:
    printer = "metadata" if stream == "v" else "ametadata"
    kind = "-vf" if stream == "v" else "-af"
    out = process.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", f"0:{stream}:0", kind,
         f"{chain},{printer}=mode=print:file=-", "-f", "null", "-"],
        check_cancel=ctx.check_cancel,
    )  # fmt: skip
    spans: list[tuple[float, float]] = []
    for line in out.splitlines():
        field, _, value = line.partition("=")
        if field == f"lavfi.{name}_start":
            spans.append((float(value), seconds))  # Sem o fim, vai até o último quadro.
        elif field == f"lavfi.{name}_end" and spans:
            spans[-1] = (spans[-1][0], float(value))
    return spans


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{seconds % 60:04.1f}".replace(".", ",")
