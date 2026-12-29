"""Grade de quadros: análise e exportação abrem o vídeo igual, e o quadro N é o mesmo."""

from fractions import Fraction
from pathlib import Path

from app.core.media import SAFE_INPUT, Probe

RATES = [
    Fraction(24000, 1001), Fraction(24), Fraction(25), Fraction(30000, 1001), Fraction(30),
    Fraction(50), Fraction(60000, 1001), Fraction(60),
]  # fmt: skip


def choose_rate(fps: float) -> Fraction:
    """FPS constante mais próximo. Celular grava variável, com médias como 29,63."""
    if fps <= 0:
        return Fraction(30)
    if fps > 60.5:  # Câmera lenta de 120 ou 240: usa a divisão exata, sem tremido.
        return next((Fraction(fps / n).limit_denominator(1001) for n in range(2, 9)
                     if fps / n <= 60.5), Fraction(60))  # fmt: skip
    return min(RATES, key=lambda rate: abs(float(rate) - fps))


def open_args(source: Path, start: float, seconds: float) -> list[str]:
    return [*SAFE_INPUT, "-ss", f"{start:.6f}", "-t", f"{seconds + 0.5:.6f}", "-i", str(source)]


def grid(rate: Fraction) -> str:
    return f"fps=fps={rate}:start_time=0"


def display_size(info: Probe) -> tuple[int, int]:
    """Tamanho como aparece na tela: com rotação e proporção do pixel aplicadas."""
    width = round(info.width * info.sar)
    return (info.height, width) if abs(info.rotation) % 180 == 90 else (width, info.height)
