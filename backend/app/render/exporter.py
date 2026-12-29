"""Gera o vídeo vertical a partir do plano, com FFmpeg."""

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from app.core import process
from app.core.errors import ClipperError
from app.core.files import atomic_path
from app.core.media import Probe, ProgressSink, is_inverted
from app.editing.plan import pieces
from app.render import frames, subtitles

RATE = 48000
PEAK_DB = -2.0  # O limitador atua nas amostras; a folga mantém o pico real abaixo de -1 dBTP.
FADE = 0.006
Samples = npt.NDArray[np.float32]


@dataclass(frozen=True)
class Quality:
    width: int
    height: int
    crf: int
    max_rate: str


QUALITIES = {
    "preview": Quality(540, 960, 26, "3M"),
    "final": Quality(1080, 1920, 18, "20M"),
}
# O som costuma passar um pouco do último quadro: ele fica parado por até meio segundo.
HOLD = "tpad=stop_mode=clone:stop_duration=0.5"
HDR = ("arib-std-b67", "smpte2084")


def render(
    source: Path, info: Probe, plan: dict[str, Any], quality: str, target: Path, ctx: ProgressSink
) -> None:
    rate = Fraction(plan["fps"])
    total = sum(b - a for a, b in plan["keep"])
    target.parent.mkdir(parents=True, exist_ok=True)

    def on_line(line: str) -> None:
        key, _, value = line.partition("=")
        if key == "frame" and value.strip().isdigit():
            ctx.progress(int(value) / total, "Gerando o vídeo")

    q = QUALITIES[quality]
    with atomic_path(target) as tmp:
        sound = tmp.with_suffix(".wav")
        graph = tmp.with_suffix(".txt")
        text = tmp.with_suffix(".ass")
        try:
            _sound(source, info, plan, rate, sound, ctx)
            layer = ""
            if plan.get("captions"):
                text.write_text(subtitles.build(plan), encoding="utf-8")
                # Só o nome, com o FFmpeg aberto na pasta: o filtro não aceita qualquer caminho.
                layer = f",ass={text.name}"
            graph.write_text(_graph(info, plan, rate, q, layer), encoding="utf-8")
            args = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1"]
            args += frames.open_args(source, plan["start"], plan["frames"] / rate)
            args += ["-i", str(sound), "-/filter_complex", str(graph)]
            args += ["-map", "[out]", "-map", "1:a:0", "-map_metadata", "-1"]
            args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(q.crf)]
            args += ["-maxrate", q.max_rate, "-bufsize", q.max_rate, "-pix_fmt", "yuv420p"]
            args += ["-g", str(round(rate * 2)), "-fps_mode", "cfr", "-r", str(rate)]
            args += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
            args += ["-color_range", "tv", "-c:a", "aac", "-b:a", "192k", "-ar", str(RATE)]
            args += ["-movflags", "+faststart", str(tmp)]
            process.run(args, check_cancel=ctx.check_cancel, on_line=on_line, cwd=target.parent)
        except process.ProcessFailed as exc:
            raise ClipperError(
                "render_failed",
                "Não consegui gerar o vídeo. O arquivo original pode estar corrompido "
                "ou o disco, cheio.",
            ) from exc
        finally:
            sound.unlink(missing_ok=True)
            graph.unlink(missing_ok=True)
            text.unlink(missing_ok=True)
        _check(tmp, total, rate)


def _check(path: Path, total: int, rate: Fraction) -> None:
    """Um arquivo que o FFmpeg fechou sem erro ainda pode ter menos quadros que o plano."""
    out = process.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=nb_frames", "-of", "csv=p=0", str(path)], timeout=60,
    )  # fmt: skip
    if abs(int(out.strip().strip(",") or 0) - total) > 1:
        raise ClipperError(
            "render_incomplete",
            "O vídeo saiu incompleto: o original tem um trecho que não consegui ler. "
            "Copie ou exporte o original de novo.",
        )


def _even(value: float) -> int:
    return max(round(value / 2) * 2, 2)


def _graph(info: Probe, plan: dict[str, Any], rate: Fraction, q: Quality, layer: str) -> str:
    parts = pieces(plan)
    hdr = info.color_transfer in HDR
    pixels = "yuv420p10le" if hdr else "yuv420p"
    names = "".join(f"[s{i}]" for i in range(len(parts)))
    lines = [f"[0:v:0]{frames.grid(rate)},{HOLD},split={len(parts)}{names}"]
    width, height = frames.display_size(info)
    for i, part in enumerate(parts):
        cut = f"[s{i}]trim=start_frame={part['from']}:end_frame={part['to']},setpts=PTS-STARTPTS"
        if part["mode"] == "crop":
            draw = _crop(part, width / height, q, pixels, i)
        elif part["mode"] == "camera":
            draw = _split(part, q, pixels, i)
        else:
            draw = _blur(plan.get("captions") or {}, width / height, q, pixels, i)
        lines.append(f"{cut},{draw},setsar=1[v{i}]")
    joined = "".join(f"[v{i}]" for i in range(len(parts)))
    # Depois de juntar, os tempos são refeitos pela contagem de quadros.
    lines.append(
        f"{joined}concat=n={len(parts)}:v=1:a=0,setpts=N/({rate})/TB,{_color(info)}{layer}[out]"
    )
    return ";\n".join(lines)


def _color(info: Probe) -> str:
    if info.color_transfer not in HDR:
        return "format=yuv420p"
    return (
        f"zscale=tin={info.color_transfer}:pin=bt2020:min=bt2020nc:t=linear:npl=203,"
        "format=gbrpf32le,zscale=p=bt709,tonemap=mobius:desat=0,"
        "zscale=t=bt709:m=bt709:p=bt709:r=tv,format=yuv420p"
    )


def _scale(width: int, height: int, pixels: str, flags: str = "lanczos") -> str:
    matrix = "" if pixels != "yuv420p" else ":out_color_matrix=bt709"
    return f"scale={width}:{height}:flags={flags}{matrix}:out_range=tv,format={pixels}"


def _crop(part: dict[str, Any], aspect: float, q: Quality, pixels: str, i: int) -> str:
    if aspect < q.width / q.height:
        tall = _even(q.width / aspect)
        return f"{_scale(q.width, tall, pixels)},crop={q.width}:{q.height}"
    wide = max(_even(q.height * aspect), q.width)
    if len(part["path"]) == 1:
        x = _even(_left(part["path"][0][1], wide, q.width))
        return (
            f"{_scale(wide, q.height, pixels)},crop={q.width}:{q.height}:{min(x, wide - q.width)}:0"
        )
    # Em 4:2:0 o recorte anda de 2 em 2 pixels e treme; em 4:4:4 anda de 1 em 1.
    full = pixels.replace("420", "444")
    moves = _expression(part, wide, q.width)
    return (
        f"{_scale(wide, q.height, pixels)},format={full},"
        f"crop={q.width}:{q.height}:'{moves}':0,format={pixels}"
    )


def _left(center: float, wide: int, width: int) -> float:
    return min(max(center * wide - width / 2, 0), wide - width)


def _expression(part: dict[str, Any], wide: int, width: int) -> str:
    """Posição por quadro, reta entre os pontos do caminho. `n` conta a partir do pedaço."""
    points = [(at - part["from"], _left(x, wide, width)) for at, x in part["path"]]
    lines = [
        (a, f"{x:.2f}+({y - x:.3f})*max(n-({a:.2f}),0)/{b - a:.2f}")
        for (a, x), (b, y) in zip(points, points[1:], strict=False)
        if b > a
    ]
    return _choose([*lines, (points[-1][0], f"{points[-1][1]:.2f}")])


def _choose(lines: list[tuple[float, str]]) -> str:
    """Divide ao meio: o FFmpeg recusa expressão com cerca de 100 `if` um dentro do outro."""
    if len(lines) == 1:
        return lines[0][1]
    half = len(lines) // 2
    return f"if(lt(n,{lines[half][0]:.2f}),{_choose(lines[:half])},{_choose(lines[half:])})"


def _top(captions: dict[str, Any], fit_h: int, q: Quality) -> int:
    """Sobe a imagem para a legenda caber embaixo. Imagem alta demais para isso fica no meio."""
    middle = (q.height - fit_h) // 2
    if "picture_bottom" in captions:
        top = captions["picture_bottom"] * q.height // 1920 - fit_h
        if top >= captions["safe"]["top"] * q.height // 1920:
            return min(top, middle) // 2 * 2
    return middle


def _split(part: dict[str, Any], q: Quality, pixels: str, i: int) -> str:
    """Câmera de quem joga em cima, jogo embaixo."""
    top = _even(q.height * part["panel"])
    a, b, c, d = part["camera"]
    left, right = part["game"]
    return (
        f"split[a{i}][b{i}];"
        f"[a{i}]crop=iw*{c - a:.4f}:ih*{d - b:.4f}:iw*{a:.4f}:ih*{b:.4f},"
        f"{_scale(q.width, top, pixels)},setsar=1[f{i}];"
        f"[b{i}]crop=iw*{right - left:.4f}:ih:iw*{left:.4f}:0,"
        f"{_scale(q.width, q.height - top, pixels)},setsar=1[g{i}];"
        f"[f{i}][g{i}]vstack"
    )


def _blur(captions: dict[str, Any], aspect: float, q: Quality, pixels: str, i: int) -> str:
    small_w, small_h = q.width // 4 // 2 * 2, q.height // 4 // 2 * 2
    fit_w, fit_h = q.width, _even(q.width / aspect)
    if fit_h > q.height:
        fit_w, fit_h = _even(q.height * aspect), q.height
    cover = max(small_w / aspect, small_h)
    back = _scale(max(_even(cover * aspect), small_w), max(_even(cover), small_h), pixels, "area")
    return (
        f"split[a{i}][b{i}];"
        f"[a{i}]{back},crop={small_w}:{small_h},gblur=sigma=12,"
        f"lutyuv=y=val*0.6+{'25.6' if '10' in pixels else '6.4'},"
        f"scale={q.width}:{q.height}:flags=bilinear[f{i}];"
        f"[b{i}]{_scale(fit_w, fit_h, pixels)}[g{i}];"
        f"[f{i}][g{i}]overlay=(W-w)/2:{_top(captions, fit_h, q)}:"
        f"format={'yuv420p10' if '10' in pixels else 'yuv420'}"
    )


def _sound(
    source: Path, info: Probe, plan: dict[str, Any], rate: Fraction, target: Path, ctx: ProgressSink
) -> None:
    raw = target.with_suffix(".f32.tmp")
    fix = "pan=stereo|c0=c0|c1=-1*c1," if is_inverted(source, info, target.parent, ctx) else ""
    try:
        process.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error",
             *frames.open_args(source, plan["start"], plan["frames"] / rate), "-map", "0:a:0",
             "-af", f"{fix}aresample={RATE}:async=1:first_pts=0", "-ac", "2", "-f", "f32le",
             str(raw)], check_cancel=ctx.check_cancel,
        )  # fmt: skip
        samples = np.fromfile(raw, np.float32).reshape(-1, 2)
    finally:
        raw.unlink(missing_ok=True)
    edited = _join(samples, plan["keep"], rate)
    level = 0.0
    for _ in range(3):  # O limitador tira um pouco do volume; a segunda volta corrige.
        _write(edited, level, target, ctx)
        measured = loudness(target, ctx)
        missing = plan["loudness_lufs"] - measured
        if measured < -60 or abs(missing) < 0.3 or level >= 24:
            break
        level = min(level + missing, 24.0)
    else:
        _write(edited, level, target, ctx)


def _join(samples: Samples, keep: list[list[int]], rate: Fraction) -> Samples:
    result = []
    for a, b in keep:
        first, last = round(a * RATE / rate), round(b * RATE / rate)
        part = np.zeros((last - first, 2), np.float32)
        have = samples[first:last]
        part[: len(have)] = have
        size = min(int(FADE * RATE), len(part) // 2)
        ramp = np.linspace(0, 1, size, dtype=np.float32)[:, None]
        part[:size] *= ramp
        part[len(part) - size :] *= ramp[::-1]
        result.append(part)
    return np.concatenate(result)


def _write(samples: Samples, level: float, target: Path, ctx: ProgressSink) -> None:
    raw = target.with_suffix(".f32.tmp")
    limit = 10 ** (PEAK_DB / 20)
    try:
        samples.tofile(raw)
        process.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac",
             "2", "-i", str(raw), "-af", f"volume={level:.2f}dB,alimiter=limit={limit:.4f}:"
             f"level=disabled:latency=1,apad,atrim=end_sample={len(samples)}",
             "-c:a", "pcm_s24le", str(target)], check_cancel=ctx.check_cancel,
        )  # fmt: skip
    finally:
        raw.unlink(missing_ok=True)


def loudness(path: Path, ctx: ProgressSink) -> float:
    out = process.run(
        ["ffmpeg", "-nostdin", "-v", "quiet", "-i", str(path), "-af",
         "ebur128=metadata=1,ametadata=mode=print:key=lavfi.r128.I:file=-", "-f", "null", "-"],
        check_cancel=ctx.check_cancel,
    )  # fmt: skip
    values = [line.split("=")[1] for line in out.splitlines() if line.startswith("lavfi.r128.I=")]
    return float(values[-1]) if values else -70.0
