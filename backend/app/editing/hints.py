"""Vícios de fala e repetições que talvez possam sair. São sugestões: nada sai sozinho."""

import re
from typing import Any

HESITATIONS = {
    "pt": {"ã", "ãh", "ahn", "hã", "hãm", "hum", "hm", "hmm", "mmm", "eh", "éé", "ééé", "uh"},
    "en": {"um", "umm", "uh", "uhm", "erm", "er", "hm", "hmm", "mmm", "mhm"},
    "es": {"eh", "ehh", "em", "mmm", "hm", "hmm"},
}  # "um" é artigo em português; "é" e "ah" costumam ter sentido.
EMPHASIS = {"não", "sim", "no", "yes", "sí", "vai", "bora", "go", "ha", "ok", "bem", "very"}
SHORT = 4  # Uma palavra só repetida: apenas as curtas, porque "muito, muito" é ênfase.
LONGEST = 6
GAP = 1.0


def find(words: list[dict[str, Any]], first: int, last: int, language: str) -> set[int]:
    """Índices sugeridos entre `first` e `last`. Da fala repetida, fica a última."""
    # Os acentos ficam: sem eles, "ã" viraria o artigo "a".
    heard = [re.sub(r"[^\w]", "", w["text"].lower()) for w in words[first : last + 1]]
    known = HESITATIONS.get(language[:2], set())
    found = {i for i, text in enumerate(heard) if text in known}
    # Um "ã" no meio não esconde a repetição.
    rest = [i for i in range(len(heard)) if i not in found and heard[i]]
    at = 0
    while at < len(rest):
        size = _repeated(words, first, heard, rest, at)
        found.update(rest[at : at + size])
        at += max(size, 1)
    return {first + i for i in found}


def _repeated(
    words: list[dict[str, Any]], first: int, heard: list[str], rest: list[int], at: int
) -> int:
    """Quantas palavras, a partir de `at`, são ditas de novo logo em seguida."""
    for size in range(LONGEST, 0, -1):
        one, two = rest[at : at + size], rest[at + size : at + 2 * size]
        said = [heard[i] for i in one]
        if len(two) < size or said != [heard[i] for i in two]:
            continue
        if len(set(said)) == 1 and (len(said[0]) > SHORT or said[0] in EMPHASIS):
            continue
        if words[first + two[0]]["start"] - words[first + one[-1]]["end"] <= GAP:
            return size
    return 0
