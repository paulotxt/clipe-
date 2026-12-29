"""Legenda dentro do plano: palavras com tempo em quadros do original e o estilo já resolvido."""

import json
import re
import unicodedata
from difflib import SequenceMatcher
from fractions import Fraction
from pathlib import Path
from typing import Any, Final, Literal

SAFE_AREAS = Path(__file__).parents[1] / "render" / "safe_areas.json"
DEFAULT: Final = "pulo"
NONE = "sem"
# No fundo desfocado, a imagem termina aqui e a legenda, de até duas linhas, fica logo abaixo.
# Fica gravado no plano: um corte já aprovado, sem isto, continua saindo como foi visto.
PICTURE_BOTTOM = 992
WHITE, CYAN, YELLOW, GREEN = "FFFFFF", "34E0FF", "FFD60A", "1FB455"
INK = "10181A"
Style = Literal["cascata", "limpo", "destaque", "caixa", "karaoke", "palavra", "etiqueta", "neon",
                "impacto", "pulo", "pilula", "marcador", "editorial", "sem"]  # fmt: skip

# Medidas em pixels de 1080x1920. As palavras entram junto com a fala. `strong` diz o que a mais
# importante ganha: "cascade" (linha própria, grande e colorida), "bold" ou "color".
# `spoken` pinta a palavra enquanto é dita. Visual tirado das legendas do usuário.
STYLES: dict[str, dict[str, Any]] = {
    "cascata": {"size": 68, "font": "Clipper Texto", "upper": False, "accent": CYAN,
                "crisp": False, "spoken": False, "strong": "cascade"},
    "limpo": {"size": 64, "font": "Clipper Texto", "upper": False, "accent": WHITE,
              "crisp": False, "spoken": False, "strong": "bold"},
    "destaque": {"size": 72, "font": "Clipper Forte", "upper": True, "accent": YELLOW,
                 "crisp": True, "spoken": True, "strong": None},
    # Os cinco abaixo vêm dos projetos estudados (D68). `behind`: forma atrás do texto, "word" na
    # palavra da vez ou "row" na linha. `together`: a tela entra inteira, na cor `idle`.
    "caixa": {"size": 68, "font": "Clipper Forte", "upper": True, "accent": WHITE,
              "crisp": True, "spoken": True, "strong": None, "together": True, "idle": WHITE,
              "behind": "word", "shape": GREEN},
    "karaoke": {"size": 68, "font": "Clipper Forte", "upper": False, "accent": YELLOW,
                "crisp": True, "spoken": True, "strong": None, "together": True, "idle": "A9B4B6"},
    "palavra": {"size": 116, "font": "Clipper Forte", "upper": True, "accent": YELLOW,
                "crisp": True, "spoken": False, "strong": "color", "single": True},
    "etiqueta": {"size": 60, "font": "Clipper Texto", "upper": False, "accent": YELLOW,
                 "crisp": True, "spoken": False, "strong": "color", "together": True,
                 "idle": WHITE, "behind": "row", "shape": "0B1416"},
    "neon": {"size": 70, "font": "Clipper Forte", "upper": False, "accent": CYAN,
             "crisp": True, "spoken": True, "strong": None, "glow": "FF2FA8"},
    # Da pesquisa do que está em alta (D70). `peak`: quanto a palavra passa do tamanho, com folga
    # reservada na tela. `hard`: sombra dura, em pixels. `motion`: como a palavra se mexe.
    "impacto": {"size": 140, "font": "Clipper Forte", "upper": True, "accent": "FF4B3E",
                "crisp": True, "spoken": False, "strong": "color", "single": True,
                "motion": "spring", "peak": 1.12, "hard": 9, "cycle": [WHITE, YELLOW, "4BE36B"]},
    "pulo": {"size": 74, "font": "Clipper Forte", "upper": False, "accent": "B8FF3D",
             "crisp": True, "spoken": True, "strong": None, "together": True, "idle": WHITE,
             "motion": "pulse", "peak": 1.12},
    "pilula": {"size": 68, "font": "Clipper Forte", "upper": False, "accent": WHITE,
               "crisp": True, "spoken": True, "strong": None, "together": True, "idle": WHITE,
               "behind": "slide", "shape": "6D3BF5"},
    "marcador": {"size": 70, "font": "Clipper Forte", "upper": False, "accent": INK,
                 "crisp": True, "spoken": False, "strong": "color",
                 "behind": "sweep", "shape": YELLOW},
    "editorial": {"size": 82, "font": "Clipper Serifa", "upper": False, "accent": "FFE08A",
                  "crisp": True, "spoken": False, "strong": "color", "motion": "focus"},
}  # fmt: skip
NAMES = (*STYLES, NONE)


def build(
    style: str,
    hook: str,
    lines: list[dict[str, Any]],
    translated: bool,
    words: list[dict[str, Any]],
    start: float,
    count: int,
    rate: Fraction,
) -> dict[str, Any] | None:
    if style == NONE:
        return None
    timed: list[list[Any]] = []
    for line in lines:
        if not line["text"]:  # Apagada pelo usuário ou à espera de tradução.
            continue
        spoken = words[line["first"] : line["last"] + 1]
        if line.get("times"):
            spoken = [{**w, "start": a, "end": b}
                      for w, (a, b) in zip(spoken, line["times"], strict=True)]  # fmt: skip
        strong = key(line["strong"])
        out = [w for i, w in enumerate(spoken, line["first"]) if i in line.get("cut", [])]
        if len(out) == len(spoken):
            continue
        if translated:
            written = translate(line["text"], [w for w in spoken if w not in out])
        else:
            written = [
                (text, a, b)
                for text, a, b in align(line["text"], spoken, trust=bool(line.get("edited")))
                if not any(w["start"] <= (a + b) / 2 <= w["end"] for w in out)
            ]
        for text, begin, end in written:
            if end <= start:  # O corte pode começar no meio da linha.
                continue
            first = min(max(round((begin - start) * rate), 0), count)
            last = min(max(round((end - start) * rate), first + 1), count)
            if last > first:
                timed.append([text, first, last, bool(strong) and key(text) == strong])
    look = dict(STYLES[style])
    if translated and look["spoken"]:  # Sem tempo exato por palavra: pinta a mais importante.
        look["spoken"], look["strong"] = False, "color"
        if look.get("motion") or look.get("behind") == "slide":  # O movimento vem da entrada.
            look["together"], look["motion"] = False, "spring"
            look["peak"] = look.get("peak", 1.08)
    return {"style": style, "look": look, "safe": safe_area(), "hook": hook,
            "translated": translated, "words": timed, "picture_bottom": PICTURE_BOTTOM}  # fmt: skip


def safe_area() -> dict[str, int]:
    """O arquivo é o mesmo para todas as redes: vale a margem mais apertada de cada lado."""
    areas = json.loads(SAFE_AREAS.read_text(encoding="utf-8"))
    networks = [area for area in areas.values() if isinstance(area, dict)]
    return {side: max(a[side] for a in networks) for side in ("top", "bottom", "left", "right")}


def retime(spoken: list[dict[str, Any]], heard: list[dict[str, Any]]) -> list[list[float]]:
    """Início e fim de cada palavra segundo o modelo melhor.

    O modelo rápido estica a palavra que vem depois de uma pausa até o começo dela, e a legenda
    sairia até 1 s antes da voz.
    """
    old, new = [key(w["text"]) for w in spoken], [key(w["text"]) for w in heard]
    match = SequenceMatcher(None, old, new, autojunk=False)
    times = [[w["start"], w["end"]] for w in spoken]
    if match.ratio() < 0.5:
        return times
    for kind, a, b, c, d in match.get_opcodes():
        if kind == "equal":
            for i in range(b - a):
                better = heard[c + i]
                if abs(better["start"] - times[a + i][0]) < 3:  # Longe demais: outra repetição.
                    times[a + i] = [better["start"], better["end"]]
        elif kind == "replace":
            spread = _spread([w["text"] for w in spoken[a:b]], heard[c:d])
            times[a:b] = [[begin, end] for _, begin, end in spread]
    # As que só o modelo rápido ouviu ficam entre as vizinhas.
    after = float("inf")
    for i in range(len(times) - 1, -1, -1):
        times[i][0] = after = min(times[i][0], after)
    for (_, end), following in zip(times, times[1:], strict=False):
        following[0] = max(following[0], min(end, following[1]))
    before = 0.0
    for i, time in enumerate(times):
        time[0] = before = max(time[0], before)
        limit = times[i + 1][0] if i + 1 < len(times) else float("inf")
        time[1] = max(min(time[1], max(limit, time[0])), time[0])
    return [[round(a, 3), round(b, 3)] for a, b in times]


def align(
    text: str, spoken: list[dict[str, Any]], trust: bool = False
) -> list[tuple[str, float, float]]:
    """Põe o texto revisado no tempo das palavras ouvidas. `trust`: foi o usuário que escreveu."""
    new = text.split()
    old, wanted = [key(w["text"]) for w in spoken], [key(x) for x in new]
    # Compara letras, não palavras: "assinchaula" vira "assiste aula" sem deixar de ser revisão.
    close = SequenceMatcher(None, "".join(old), "".join(wanted), autojunk=False).ratio()
    if close < 0.6 and not trust:
        return [(w["text"].strip(), w["start"], w["end"]) for w in spoken]  # Fica o que foi ouvido.
    match = SequenceMatcher(None, old, wanted, autojunk=False)
    result: list[tuple[str, float, float]] = []
    for kind, a, b, c, d in match.get_opcodes():
        if kind == "equal":
            result += [(new[c + i], spoken[a + i]["start"], spoken[a + i]["end"])
                       for i in range(b - a)]  # fmt: skip
        elif d > c and b > a:
            result += _spread(new[c:d], spoken[a:b])
        elif d > c:  # Palavra acrescentada: divide o tempo com a vizinha.
            near = spoken[max(a - 1, 0)]
            if result:
                result, last = result[:-1], result[-1][0]
                result += _spread([last, *new[c:d]], [near])
            else:
                result += _spread(new[c:d], [{**near, "end": near["start"] + 0.05}])
    return result


def translate(text: str, spoken: list[dict[str, Any]]) -> list[tuple[str, float, float]]:
    return _spread(text.split(), spoken)


def _spread(new: list[str], spoken: list[dict[str, Any]]) -> list[tuple[str, float, float]]:
    """Reparte o tempo falado pelo tamanho de cada palavra, sem ocupar as pausas."""
    talk = sum(w["end"] - w["start"] for w in spoken)
    letters = sum(len(x) + 1 for x in new)

    def at(share: float, closing: bool) -> float:
        left = share * talk
        for w in spoken:
            size = w["end"] - w["start"]
            if left < size - 1e-9 or (closing and left <= size + 1e-9):
                return float(w["start"] + left)
            left -= size
        return float(spoken[-1]["end"])

    result, done = [], 0
    for text in new:
        begin = at(done / letters, False)
        done += len(text) + 1
        result.append((text, begin, max(at(done / letters, True), begin)))
    return result


def key(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in plain if not unicodedata.combining(c)))
