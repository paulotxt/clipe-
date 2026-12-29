"""Legenda e gancho animados em ASS, no tempo do vídeo cortado e dentro da área segura."""

import json
from fractions import Fraction
from functools import cache
from pathlib import Path
from typing import Any

from app.editing.plan import clock

FONTS = Path(__file__).parent / "fonts"
WIDTH, HEIGHT = 1080, 1920
LINE = 1.2  # Altura da linha nestas fontes. O libass mede o tamanho por ela, não pela letra.
MAX_SECONDS = 3.0
PAUSE = 0.6
LEAD = 0.1  # A palavra começa a surgir antes de ser dita e está inteira quando é ouvida.
EXIT_MS = 90
SLIDE_MS = 120
HOOK_SECONDS = 4.0
STEP = 54  # Quanto cada linha da cascata anda para a direita.
EDGE = 12  # Folga para contorno e sombra.
GAP = 34
RISE = 16  # A palavra sobe isto ao entrar.
SPACE = 0.26  # Espaço entre palavras, em relação ao tamanho da letra.
HOOK_SIZE, HOOK_BOX, HOOK_PAD = 54, "041C1E", 22
BOX_X, BOX_Y = 11, 6  # Folga da forma atrás do texto.
SINGLE_MIN = 0.35  # Uma palavra por vez: a que passa mais rápido que isto entra com a seguinte.
ENDINGS = (".", "?", "!", "…")
WEAK = set(
    "a o as os um uma uns umas e ou de do da dos das em no na nos nas ao à aos às por pelo pela "
    "para pra pro com sem que se não mas como meu minha seu sua esse essa este esta é foi eu ele "
    "ela muito mais tão já cada".split()
)

Word = dict[str, Any]
Row = dict[str, Any]


def build(plan: dict[str, Any]) -> str:
    data, rate = plan["captions"], Fraction(plan["fps"])
    look, safe = data["look"], data["safe"]
    # Mesma margem dos dois lados, para o texto ficar no meio da tela.
    room = WIDTH - 2 * max(safe["left"], safe["right"]) - 2 * EDGE
    bottom = HEIGHT - safe["bottom"] - EDGE - RISE
    total = float(sum(b - a for a, b in plan["keep"]) / rate)
    events, calm = [], 0.0
    if data["hook"]:
        event, above = _hook(plan, look, room, bottom, total)
        events.append(event)
        calm = HOOK_SECONDS + LEAD if above else 0.0  # Tela alta bateria no gancho.
    # Sob a imagem inteira só cabem duas linhas.
    blurred = any(s["mode"] == "blur" for s in plan["shots"])
    most = 2 if blurred and "picture_bottom" in data else 3
    words = _on_screen(data["words"], plan["keep"], rate)
    # A palavra que passa do tamanho e a sombra dura também cabem na área segura.
    room = int(room / look.get("peak", 1)) - 2 * look.get("hard", 0)
    for i, cue in enumerate(cues(words, look, room, total, calm, most)):
        if "cycle" in look:
            look = {**look, "idle": look["cycle"][i % len(look["cycle"])]}
        events += _caption(cue, look, room, bottom - look.get("hard", 0))
    border = "1,6,0"
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {WIDTH}", f"PlayResY: {HEIGHT}",
        "WrapStyle: 2", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        _style("legenda", look["font"], look["size"], "000000", 0 if look["crisp"] else 0x30,
               border),
        # BorderStyle 4 é uma caixa só para o texto todo; a folga dela é o valor de Shadow.
        _style("gancho", "Clipper Texto", HOOK_SIZE, HOOK_BOX, 0x14, f"4,0,{HOOK_PAD}"),
        "", "[Fonts]", _embedded(), "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, "",
    ])  # fmt: skip


def _on_screen(words: list[list[Any]], keep: list[list[int]], rate: Fraction) -> list[Word]:
    move = clock(keep, rate)
    return [{"text": text, "start": move(first), "end": move(last), "strong": strong}
            for text, first, last, strong in words]  # fmt: skip


def cues(
    words: list[Word],
    look: dict[str, Any],
    room: int,
    total: float,
    calm: float = 0.0,
    most: int = 3,
) -> list[dict[str, Any]]:
    """Telas que não passam por cima de pausa nem de fim de frase. Antes de `calm`, uma linha só."""
    runs: list[list[Word]] = []
    for word in words:
        word = {**word, "text": word["text"].upper() if look["upper"] else word["text"]}
        last = runs[-1][-1] if runs else None
        if last and word["start"] - last["end"] < PAUSE and not last["text"].endswith(ENDINGS):
            runs[-1].append(word)
        else:
            runs.append([word])
    groups = [
        group
        for run in runs
        for group in (_one_by_one(run) if look.get("single")
                      else _divide(run, look, room, calm, most))
    ]  # fmt: skip
    starts = [max(group[0]["start"] - LEAD, 0.0) for group in groups]
    result = []
    for i, group in enumerate(groups):
        after = starts[i + 1] if i + 1 < len(groups) else total
        end = min(max(group[-1]["end"] + 0.3, starts[i] + 0.8), after)
        if after - end < 0.25:  # Sem piscar entre uma tela e outra.
            end = after
        if end > starts[i]:
            rows = _rows(group, look, room, group[0]["start"] >= calm)
            result.append({"words": group, "rows": rows, "start": starts[i], "end": end})
    return result


def _one_by_one(run: list[Word]) -> list[list[Word]]:
    """Uma palavra por tela. As curtas demais para ler, como "de", entram com a seguinte."""
    groups: list[list[Word]] = [[]]
    for i, word in enumerate(run):
        groups[-1].append(word)
        until = run[i + 1]["start"] if i + 1 < len(run) else word["end"] + 0.3
        short = until - groups[-1][0]["start"] < SINGLE_MIN or word["text"].lower() in WEAK
        if i + 1 < len(run) and not (short and len(groups[-1]) < 3):
            groups.append([])
    return groups


def _divide(
    run: list[Word], look: dict[str, Any], room: int, calm: float, most: int
) -> list[list[Word]]:
    """Melhor divisão da frase em telas: cheias, sem palavra solta e sem parar em "de" ou "que"."""
    best: list[tuple[float, int]] = [(0.0, 0)]  # Custo até a palavra i e onde começa a última tela.
    for end in range(1, len(run) + 1):
        options = []
        for start in range(end - 1, -1, -1):
            group = run[start:end]
            seconds = group[-1]["end"] - group[0]["start"]
            rows = _rows(group, look, room, group[0]["start"] >= calm)
            limit = 1 if group[0]["start"] < calm else most if any(r["big"] for r in rows) else 2
            if start < end - 1 and (seconds > MAX_SECONDS or len(rows) > limit):
                break
            wide = width(" ".join(w["text"] for w in group), look["size"], look["font"])
            cost = 0.15 + (1 - min(wide / (2 * room), 1)) ** 2 + (0.6 if seconds < 0.5 else 0)
            if end < len(run):
                tail = group[-1]["text"].lower()
                cost += 0.5 if tail in WEAK else -0.2 if tail.endswith((",", ";", ":")) else 0
            options.append((best[start][0] + cost, start))
        best.append(min(options))
    groups, end = [], len(run)
    while end:
        start = best[end][1]
        groups.append(run[start:end])
        end = start
    return groups[::-1]


def _rows(group: list[Word], look: dict[str, Any], room: int, cascade: bool) -> list[Row]:
    """Linhas de uma tela. Na cascata, a palavra forte ganha uma linha só dela."""
    strong = next((i for i, w in enumerate(group) if w["strong"]), None)
    if strong is None or not cascade or look["strong"] != "cascade":
        return _plain(group, look, room)
    text = _bare(group[strong]["text"]).upper()
    font = "Clipper Forte"
    size = min(int(look["size"] * 1.9), int(room / width(text, 1, font)))
    big = {"words": [{**group[strong], "text": text, "font": font}], "size": size, "big": True}
    return [*_plain(group[:strong], look, room), big, *_plain(group[strong + 1 :], look, room)]


def _plain(words: list[Word], look: dict[str, Any], room: int) -> list[Row]:
    if not words:
        return []
    bold = look["strong"] == "bold"
    words = [{**w, "font": "Clipper Forte" if bold and w["strong"] else look["font"]}
             for w in words]  # fmt: skip
    sizes = [width(w["text"], 1, w["font"]) for w in words]
    if look.get("single"):  # Tudo na mesma linha, do tamanho que couber.
        whole = sum(sizes) + SPACE * (len(sizes) - 1)
        size = min(look["size"], int(room / whole))
        return [{"words": words, "size": size, "big": False}]
    size = _fit(sizes, look["size"], room)
    rows = [[words[i] for i in row] for row in _wrap(sizes, size, room)]
    if not look["upper"]:
        rows = [[*row[:-1], {**row[-1], "text": _bare(row[-1]["text"])}] for row in rows]
    return [{"words": row, "size": size, "big": False} for row in rows]


def _bare(text: str) -> str:
    """Sem ponto ou vírgula no fim da linha: a quebra já faz a pausa."""
    return text.rstrip(".,;:") or text


def _caption(cue: dict[str, Any], look: dict[str, Any], room: int, bottom: int) -> list[str]:
    rows = cue["rows"]
    cascade = any(row["big"] for row in rows)
    sizes = [[width(w["text"], r["size"], w["font"]) for w in r["words"]] for r in rows]
    wide = [sum(z) + SPACE * r["size"] * (len(z) - 1) for z, r in zip(sizes, rows, strict=True)]
    left, right = (WIDTH - room) / 2, (WIDTH + room) / 2
    if cascade:
        reach = max(i * STEP + w for i, w in enumerate(wide))
        base = (WIDTH - reach) / 2
        lefts = [min(max(base + i * STEP, left), right - w) for i, w in enumerate(wide)]
    else:
        lefts = [(WIDTH - w) / 2 for w in wide]

    baseline = bottom - 0.24 * rows[-1]["size"]
    baselines = [baseline]
    for lower, upper in zip(rows[::-1], rows[-2::-1], strict=False):
        baselines.append(baselines[-1] - 0.8 * lower["size"] - 0.32 * upper["size"])

    events = []
    behind = look.get("behind")
    pill: tuple[float, float, float] | None = None  # Meio e largura da anterior, e a linha.
    for row, size, whole, x, y in zip(rows, sizes, wide, lefts, baselines[::-1], strict=True):
        middle = y - 0.36 * row["size"]
        if behind == "row":
            events.append(_box(look, cue["start"], cue["end"], x, middle, whole, row["size"]))
        for word, wide_word in zip(row["words"], size, strict=True):
            if behind == "word" and look["spoken"]:
                # Fica até a palavra seguinte, para não piscar entre as duas.
                nexts = [w["start"] for w in cue["words"] if w["start"] >= word["end"]]
                until = min([*nexts, word["end"] + 0.3, cue["end"]])
                start = max(word["start"], cue["start"])
                if until > start:
                    events.append(_box(look, start, until, x, middle, wide_word, row["size"]))
            elif behind == "word" and word["strong"]:
                events.append(
                    _box(look, cue["start"], cue["end"], x, middle, wide_word, row["size"])
                )
            elif behind in ("slide", "sweep") and (look["spoken"] or word["strong"]):
                start = max(word["start"] - (0 if look["spoken"] else LEAD), cue["start"])
                until = cue["end"]
                if look["spoken"]:
                    until = _next(word, cue)
                here = (x + wide_word / 2, wide_word, middle)
                if until > start:
                    before = pill if pill and pill[2] == middle else None
                    events.append(_moving(look, start, until, here, before, row["size"]))
                    pill = here
            events += _word(word, row, look, cue, x + wide_word / 2, middle, wide_word)
            x += wide_word + SPACE * row["size"]
    return events


def _next(word: Word, cue: dict[str, Any]) -> float:
    """Quando a palavra seguinte da tela começa; na última, quando a tela acaba."""
    after = [w["start"] for w in cue["words"] if w["start"] >= word["end"]]
    return float(min([*after, cue["end"]]))


def _box(
    look: dict[str, Any], start: float, end: float, x: float, middle: float, wide: float, size: int
) -> str:
    """Retângulo de cantos redondos atrás da palavra ou da linha."""
    path, _, h = _round(wide, size, 14)
    tags = (
        rf"\an7\pos({x - BOX_X:.0f},{middle - h / 2:.0f})\bord0\shad0\fad(60,60)"
        rf"\c{_color(look['shape'])}\p1"
    )
    return _event("legenda", start, end, f"{{{tags}}}{path}")


def _moving(
    look: dict[str, Any],
    start: float,
    end: float,
    here: tuple[float, float, float],
    before: tuple[float, float, float] | None,
    size: int,
) -> str:
    """Forma que desliza da palavra anterior até esta, ou faixa que varre da esquerda."""
    x, wide, middle = here
    path, w, h = _round(wide, size, 24 if look["behind"] == "slide" else 6)
    left, top = x - w / 2, middle - h / 2
    tags = rf"\an7\pos({left:.0f},{top:.0f})\fad(60,60)"
    if look["behind"] == "sweep":
        a, b, c = round(left) - 1, round(top) - 1, round(top) + h + 1
        tags = (
            rf"\an7\pos({left:.0f},{top:.0f})\fad(0,{EXIT_MS})\clip({a},{b},{a + 1},{c})"
            rf"\t(0,140,0.6,\clip({a},{b},{a + w + 2},{c}))"
        )
    elif before:
        old = before[1] + 2 * BOX_X
        tags = (
            rf"\an7\move({before[0] - old / 2:.0f},{top:.0f},{left:.0f},{top:.0f},0,{SLIDE_MS})"
            rf"\fscx{100 * old / w:.0f}\t(0,{SLIDE_MS},\fscx100)"
        )
    tags += rf"\bord0\shad0\c{_color(look['shape'])}\p1"
    return _event("legenda", start, end, f"{{{tags}}}{path}")


def _round(wide: float, size: int, r: int) -> tuple[str, int, int]:
    w, h = round(wide + 2 * BOX_X), round(0.92 * size + 2 * BOX_Y)
    k = round(r * 0.45)
    path = (
        f"m {r} 0 l {w - r} 0 b {w - k} 0 {w} {k} {w} {r} l {w} {h - r} "
        f"b {w} {h - k} {w - k} {h} {w - r} {h} l {r} {h} b {k} {h} 0 {h - k} 0 {h - r} "
        f"l 0 {r} b 0 {k} {k} 0 {r} 0"
    )
    return path, w, h


def _word(
    word: Word,
    row: Row,
    look: dict[str, Any],
    cue: dict[str, Any],
    x: float,
    y: float,
    wide: float,
) -> list[str]:
    """Cada palavra é um texto próprio, que surge na hora da fala e some com a tela."""
    together = bool(look.get("together"))
    start = cue["start"] if together else min(max(word["start"] - LEAD, cue["start"]),
                                              cue["end"] - 0.05)  # fmt: skip
    color, after = look["idle"] if "cycle" in look else "FFFFFF", ""
    motion = look.get("motion")
    if together and look["spoken"]:
        color = look["idle"]
        begin = max(round((word["start"] - start) * 1000), 0)
        # A pílula só sai quando desliza para a seguinte.
        until = _next(word, cue) if look.get("behind") == "slide" else word["end"]
        said = max(round((until - start) * 1000), begin + 120)
        after = (
            rf"\t({begin},{begin + 60},\c{_color(look['accent'])})"
            rf"\t({said},{said + 120},\c{_color('FFFFFF')})"
        )
        if motion == "pulse":  # Cresce só até onde não encosta na vizinha.
            most = round(100 * min(look["peak"], 1 + 2 * (SPACE * row["size"] - 9) / wide))
            after += (
                rf"\t({begin},{begin + 90},\fscx{most}\fscy{most})"
                rf"\t({said},{said + 120},\fscx100\fscy100)"
            )
        elif look.get("behind") == "slide":  # Dentro da pílula, sem contorno.
            after += rf"\t({begin + 60},{begin + SLIDE_MS},\bord0)\t({said},{said + 120},\bord6)"
    elif look["spoken"]:
        color = look["accent"]
        said = max(round((word["end"] - start) * 1000), 120)
        after = rf"\t({said},{said + 120},\c{_color('FFFFFF')})"
    elif row["big"] or (word["strong"] and look["strong"] == "color"):
        color = look["accent"]
    if row["big"]:  # Cresce até o tamanho certo, sem passar dele: fica na área segura.
        enter = rf"\pos({x:.0f},{y:.0f})\fscx70\fscy70\t(0,220,0.5,\fscx100\fscy100)"
    elif together:
        enter = rf"\pos({x:.0f},{y:.0f})"
    elif motion == "spring":  # Passa um pouco do tamanho e volta.
        most = round(100 * min(look["peak"], 1 + 2 * (SPACE * row["size"] - 9) / wide)
                     if len(row["words"]) > 1 else 100 * look["peak"])  # fmt: skip
        enter = (
            rf"\pos({x:.0f},{y:.0f})\fscx60\fscy60\t(0,100,\fscx{most}\fscy{most})"
            r"\t(100,190,\fscx100\fscy100)"
        )
    elif motion == "focus":  # Entra desfocada e ganha nitidez.
        enter = rf"\pos({x:.0f},{y:.0f})\blur9\t(0,240,\blur3)"
    elif look["spoken"] or look.get("single"):
        enter = rf"\pos({x:.0f},{y:.0f})\fscx82\fscy82\t(0,130,0.5,\fscx100\fscy100)"
    else:
        enter = rf"\move({x:.0f},{y + RISE:.0f},{x:.0f},{y:.0f},0,150)"
    soft = "" if look["crisp"] or motion == "focus" else r"\blur6"
    tags = (
        rf"\an5{enter}\fad(110,{EXIT_MS})\fn{word['font']}\fs{_ass(row['size'])}\c{_color(color)}"
    )
    text = _escape(word["text"])
    if "behind" in look:
        inside = look["behind"] in ("slide", "sweep") and word["strong"] and not look["spoken"]
        tags += {"row": r"\bord0", "word": r"\bord4"}.get(look["behind"], "")
        tags += r"\bord0" if inside else ""
    events = [_event("legenda", start, cue["end"], f"{{{tags}{soft}{after}}}{text}", 2)]
    if "glow" in look:  # O brilho é uma cópia borrada por baixo da letra nítida.
        shine = rf"\1a&HFF&\bord9\blur9\3c{_color(look['glow'])}\shad0"
        events.insert(0, _event("legenda", start, cue["end"], f"{{{tags}{shine}}}{text}", 1))
    if "hard" in look:  # A sombra dura é uma cópia preta, um pouco abaixo e à direita.
        d = look["hard"]
        dark = tags.replace(rf"\pos({x:.0f},{y:.0f})", rf"\pos({x + d:.0f},{y + d:.0f})")
        dark += rf"\c{_color('000000')}"
        events.insert(0, _event("legenda", start, cue["end"], f"{{{dark}}}{text}", 1))
    return events


def _hook(
    plan: dict[str, Any], look: dict[str, Any], room: int, bottom: int, total: float
) -> tuple[str, bool]:
    """Devolve também se ficou logo acima da legenda."""
    words = plan["captions"]["hook"].split()
    sizes = [width(w, 1, "Clipper Texto") for w in words]
    room -= 2 * HOOK_PAD
    size = HOOK_SIZE
    while size > 44 and (len(_wrap(sizes, size, room)) > 2 or _fit(sizes, size, room) < size):
        size -= 2
    size = _fit(sizes, size, room)
    move = clock(plan["keep"], Fraction(plan["fps"]))
    above = any(
        s["mode"] != "blur" and move(s["to"]) > 0 and move(s["from"]) < HOOK_SECONDS
        for s in plan["shots"]
    )
    if above:  # Em cima, cobriria os olhos.
        y = bottom - round(1.2 * look["size"]) - GAP - HOOK_PAD
        place = rf"\an2\move({WIDTH // 2},{y + 26},{WIDTH // 2},{y},0,200)"
    else:  # No alto, sobre o fundo desfocado, sem cobrir a imagem.
        y = plan["captions"]["safe"]["top"] + HOOK_PAD + 4
        place = rf"\an8\move({WIDTH // 2},{y + 26},{WIDTH // 2},{y},0,200)"
    rows = r"\N".join(" ".join(_escape(words[i]) for i in row)
                      for row in _wrap(sizes, size, room))  # fmt: skip
    tags = rf"{{{place}\fad(160,160)\fs{_ass(size)}}}"
    return _event("gancho", 0, min(HOOK_SECONDS, total), tags + rows), above


def _ass(size: int) -> int:
    return round(size * LINE)


def _style(name: str, font: str, size: int, back: str, alpha: int, border: str) -> str:
    return (
        f"Style: {name},{font},{_ass(size)},{_color('FFFFFF')},{_color('FFFFFF')},"
        f"{_color(back, alpha)},{_color(back, alpha)},0,0,0,0,100,100,0,0,{border},5,0,0,0,1"
    )


def _color(rgb: str, alpha: int = 0) -> str:
    return f"&H{alpha:02X}{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def _event(style: str, start: float, end: float, text: str, layer: int = 0) -> str:
    return f"Dialogue: {layer},{_time(start)},{_time(end)},{style},,0,0,0,,{text}"


def _time(seconds: float) -> str:
    cents = round(seconds * 100)
    return f"{cents // 360000}:{cents // 6000 % 60:02d}:{cents // 100 % 60:02d}.{cents % 100:02d}"


def _escape(text: str) -> str:
    """`{`, `}` e `\\` são comandos em ASS. Trocados por parecidos, nada vindo do texto executa."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


@cache
def _widths() -> dict[str, dict[str, int]]:
    data: dict[str, dict[str, int]] = json.loads((FONTS / "widths.json").read_text("utf-8"))
    return data


def width(text: str, size: float, font: str) -> float:
    table = _widths()[font]
    return sum(table.get(c, 1000) for c in text) / 1000 * size


def _fit(sizes: list[float], size: int, room: int) -> int:
    """Diminui a letra só quando uma palavra sozinha não cabe. `sizes`: larguras na letra 1."""
    widest = max(sizes) * size
    return size if widest <= room else int(size * room / widest)


def _wrap(sizes: list[float], size: int, room: int) -> list[list[int]]:
    """Índices de cada linha. Com duas, escolhe a quebra que deixa as larguras parecidas."""

    def wide(row: list[int]) -> float:
        return (sum(sizes[i] for i in row) + SPACE * (len(row) - 1)) * size

    rows: list[list[int]] = [[]]
    for i in range(len(sizes)):
        if rows[-1] and wide([*rows[-1], i]) > room:
            rows.append([])
        rows[-1].append(i)
    if len(rows) != 2:
        return rows
    everything = [*rows[0], *rows[1]]
    cut = min(
        range(1, len(everything)), key=lambda c: max(wide(everything[:c]), wide(everything[c:]))
    )
    return [everything[:cut], everything[cut:]]


@cache
def _embedded() -> str:
    """Fontes dentro do ASS: funciona em qualquer pasta e não depende das fontes do Windows."""
    out = []
    for path in sorted(FONTS.glob("*.ttf")):
        data = path.read_bytes()
        text = bytearray()
        for i in range(0, len(data), 3):
            part = data[i : i + 3]
            value = int.from_bytes(part.ljust(3, b"\0"), "big")
            text += bytes(((value >> s) & 63) + 33 for s in (18, 12, 6, 0))[: len(part) + 1]
        lines = text.decode("ascii")
        out.append(f"fontname: {path.name}")
        out += [lines[i : i + 80] for i in range(0, len(lines), 80)]
    return "\n".join(out)
