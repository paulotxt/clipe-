"""Refaz as amostras dos estilos de legenda mostradas na tela, com o mesmo código dos vídeos.

Cada estilo ganha uma animação (WebP) e uma imagem parada (PNG), para quem reduz os movimentos.

Uso, dentro de `backend`: .venv\\Scripts\\python.exe tools\\amostras.py
"""

import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.editing import captions, plan  # noqa: E402
from app.render import subtitles  # noqa: E402

TARGET = Path(__file__).parents[2] / "frontend" / "public" / "estilos"
WORDS = "Isso muda tudo agora".split()
STRONG, MOMENT = "tudo", 1.2  # Segundo em que "tudo" está sendo dito.
LOOP = 2.6


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    words = [{"text": w, "start": i * 0.5, "end": i * 0.5 + 0.45} for i, w in enumerate(WORDS)]
    line = {"first": 0, "last": len(WORDS) - 1, "text": " ".join(WORDS), "strong": STRONG}
    for style in captions.STYLES:
        data = captions.build(style, "", [line], False, words, 0, 90, Fraction(30))
        made = {"version": plan.VERSION, "fps": "30", "keep": [[0, 90]], "captions": data,
                "shots": [{"from": 0, "to": 90, "mode": "crop"}]}  # fmt: skip
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "l.ass").write_text(subtitles.build(made), encoding="utf-8")
            subprocess.run(
                ["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "gradients=s=1080x1920:c0=0x3B5A63:c1=0x6B5A4A:x0=0:y0=900:x1=1080:y1=1300:"
                 "d=3:r=30:speed=0.00001",
                 "-filter_complex", "ass=l.ass,crop=800:360:140:880,scale=400:-2,split[a][b]",
                 "-map", "[a]", "-ss", str(MOMENT), "-frames:v", "1",
                 str(TARGET / f"{style}.png"),
                 "-map", "[b]", "-t", str(LOOP), "-r", "15", "-c:v", "libwebp_anim", "-loop", "0",
                 "-quality", "70", str(TARGET / f"{style}.webp")],
                check=True, cwd=folder,
            )  # fmt: skip
        print(style)


if __name__ == "__main__":
    main()
