"""Escolha dos cortes: candidatos por bloco, depois uma leitura fria só com o texto de cada um."""

import hashlib
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from app.analysis import plays, prompts, texts
from app.analysis.lines import Line
from app.analysis.provider import EFFORT, MODEL_IDS, PRICES, AIError, Provider, dollars
from app.core.errors import ClipperError
from app.core.files import read_json, write_json

BLOCK_SECONDS = 30 * 60
OVERLAP_SECONDS = 4 * 60
ATTEMPTS = 3
CHARS_PER_TOKEN = 2.6
JUDGE_CHARS = 17_000  # Texto dos candidatos na leitura final, por bloco.
AFTER_SECONDS = 15  # Fala depois do trecho, mostrada na leitura final para achar o desfecho.
IMAGE_CHARS = 5_700  # Uma folha de quadros pesa como este tanto de texto: medido em 19 folhas.
GROW_PAUSE = 3.0  # Um trecho curto não atravessa uma pausa maior que esta para crescer.
# Tokens de saída por chamada, com o raciocínio: medido em um podcast de 42 minutos, com folga.
OUTPUT = {"opus": 5000, "sonnet": 8000, "haiku": 16000}


class Context(Protocol):
    def progress(self, fraction: float, message: str) -> None: ...
    def check_cancel(self) -> None: ...
    def milestone(self) -> None: ...


class Ledger(Protocol):
    """Gasto da tarefa. Fica no banco para sobreviver a quedas e retomadas."""

    def left(self) -> float: ...
    def open(self, purpose: str, estimate: float) -> int: ...
    def close(self, call: int, cost: float, ok: bool) -> None: ...


@dataclass(frozen=True)
class Candidate:
    first: int  # Números de linha.
    last: int
    kind: str
    hook: str
    title: str
    reason: str
    risks: str
    scores: dict[str, int]


@dataclass(frozen=True)
class Selection:
    clips: list[Candidate]
    rejected: list[dict[str, Any]]
    note: str


class Invalid(Exception):
    """A resposta não respeita as regras; o texto volta para a IA corrigir."""


def split(lines: list[Line]) -> list[list[Line]]:
    blocks: list[list[Line]] = []
    start = lines[0].start
    while True:
        block = [x for x in lines if start <= x.start < start + BLOCK_SECONDS]
        rest = [x for x in lines if x.start >= start + BLOCK_SECONDS]
        # Uma sobra curta entra no bloco atual em vez de virar uma chamada a mais.
        if rest and rest[-1].end - rest[0].start < OVERLAP_SECONDS * 2:
            block, rest = block + rest, []
        if block:
            blocks.append(block)
        if not rest:
            return blocks
        start = max(start + BLOCK_SECONDS - OVERLAP_SECONDS, 0)


def _price(model: str, chars: int) -> float:
    into, out = PRICES[model]
    # O Claude Code grava a entrada em cache, o que custa o dobro.
    return (chars / CHARS_PER_TOKEN * into * 2 + OUTPUT[model] * out) / 1_000_000


class Selector:
    def __init__(
        self,
        provider: Provider,
        model: str,
        cache: Path,
        ledger: Ledger,
        ctx: Context,
        video: str,
    ) -> None:
        self._video = f"Nome do vídeo: {' '.join(video.split())[:150]}\n\n"
        self._provider = provider
        self._model = model
        self._cache = cache
        self._ledger = ledger
        self._ctx = ctx

    def _show(self, lines: list[Line]) -> str:
        return self._video + "\n".join(
            f"[{x.id}] {int(x.start // 60)}:{int(x.start % 60):02d} {x.text}" for x in lines
        )

    def estimate(self, lines: list[Line], looks: int = 0) -> float:
        """Estimativa do que falta gastar: blocos já respondidos não contam."""
        seeing = 0.0
        if looks:
            seeing = _price(self._model, len(plays.SYSTEM) + looks * IMAGE_CHARS)
            seeing += _price(self._model, len(texts.PLAY_SYSTEM))
        if not lines:
            return seeing
        blocks = split(lines)
        pending = [
            _price(self._model, len(prompts.FIND) + len(self._show(block)))
            for block in blocks
            if not self._path(prompts.FIND, self._show(block), prompts.FIND_SCHEMA).is_file()
        ]
        writing = math.ceil(prompts.MAX_CLIPS / texts.BATCH) * _price(
            self._model, len(texts.SYSTEM) + JUDGE_CHARS // 2
        )
        judging = _price(self._model, len(prompts.JUDGE) + JUDGE_CHARS * len(blocks))
        return sum(pending) + judging + writing + seeing

    def run(self, lines: list[Line]) -> Selection:
        if not lines or lines[-1].end - lines[0].start < prompts.MIN_SECONDS:
            return Selection([], [], "Não há fala suficiente neste vídeo para um corte.")
        by_id = {x.id: x for x in lines}
        blocks = split(lines)
        found: list[Candidate] = []
        notes: list[str] = []
        for i, block in enumerate(blocks):
            where = f"{_clock(block[0].start)} a {_clock(block[-1].end)}"
            self._ctx.progress(i / (len(blocks) + 1), f"Procurando bons trechos: {where}")
            try:
                found += self._ask(
                    f"bloco {i + 1}", prompts.FIND, self._show(block), prompts.FIND_SCHEMA,
                    check=partial(_candidates, block=block),
                )  # fmt: skip
            except AIError as exc:
                if exc.code != "ai_refused":
                    raise
                notes.append(f"A IA recusou analisar de {where}; esse pedaço ficou de fora.")
        pool: list[Candidate] = []
        rejected: list[dict[str, Any]] = []
        for item in sorted(found, key=lambda c: (c.first, c.last)):
            item = _grow(item, by_id)
            seconds = by_id[item.last].end - by_id[item.first].start
            if not prompts.MIN_SECONDS <= seconds <= prompts.MAX_SECONDS:
                rejected.append(_reject(item, by_id, f"Duração fora do limite: {seconds:.0f} s."))
            elif not any(_overlap(item, other, by_id) > 0.7 for other in pool):
                pool.append(item)
        if not pool:
            return Selection([], rejected, " ".join([*notes, "Nenhum trecho se sustenta sozinho."]))

        self._ctx.progress(len(blocks) / (len(blocks) + 1), "Relendo cada trecho sem o contexto")
        text = self._video + "\n\n".join(
            f"### Candidato {n}\nTítulo: {c.title}\nGancho: {c.hook}\n"
            + "\n".join(f"[{i}] {by_id[i].text}" for i in range(c.first, c.last + 1))
            + "".join(f"\nVem depois: [{i}] {by_id[i].text}" for i in _after(c, by_id))
            for n, c in enumerate(pool, 1)
        )
        verdicts = self._ask(
            "leitura final", prompts.JUDGE, text, prompts.JUDGE_SCHEMA,
            check=lambda d: _verdicts(d, pool, by_id),
        )  # fmt: skip
        clips: list[Candidate] = []
        for item, approved, opinion in verdicts:
            if not approved:
                rejected.append(_reject(item, by_id, opinion))
            elif any(_overlap(item, other, by_id) > 0.2 for other in clips):
                rejected.append(_reject(item, by_id, "Repete um trecho já escolhido."))
            elif len(clips) == prompts.MAX_CLIPS:
                rejected.append(_reject(item, by_id, "Bom, mas ficou abaixo dos 10 primeiros."))
            else:
                clips.append(item)
        if len(clips) < prompts.MAX_CLIPS:
            notes.append(
                f"Escolhi {len(clips)} de {len(found)} trechos avaliados. "
                "Os demais não se sustentam sozinhos ou repetem outro. Não completei a lista."
            )
        else:
            notes.append(f"Escolhi os {len(clips)} melhores de {len(found)} trechos avaliados.")
        return Selection(clips, rejected, " ".join(notes))

    def see(
        self, looks: list[plays.Look], lines: list[Line], seconds: float
    ) -> tuple[list[plays.Play], list[dict[str, Any]]]:
        """Julga as folhas de quadros. Devolve as jogadas aprovadas, da melhor para a pior."""
        verdicts = self._ask(
            "jogadas", plays.SYSTEM, self._video + plays.show(looks), plays.SCHEMA,
            check=lambda d: _seen(d, looks), images=[x.picture for x in looks],
        )  # fmt: skip
        good: list[plays.Play] = []
        rejected = []
        for item in verdicts:
            play = plays.cut(item, looks[item["momento"] - 1], lines, seconds)
            why = play.reason
            if item["aprovado"]:
                if any(_shared(play, other) > 0.2 for other in good):
                    why = "Repete uma jogada já escolhida."
                elif len(good) == plays.MAX_PLAYS:
                    why = f"Boa, mas ficou abaixo das {plays.MAX_PLAYS} primeiras."
                else:
                    good.append(play)
                    continue
            rejected.append(
                {
                    "start": play.start,
                    "end": play.end,
                    "title": play.title or "Momento sem fala",
                    "reason": why,
                }
            )
        return good, rejected

    def write(self, pieces: list[texts.Piece], language: str) -> list[dict[str, Any] | None]:
        """Legenda, gancho e textos de publicação. None: a IA recusou aquele grupo."""
        system = texts.PLAY_SYSTEM if any(p.seen for p in pieces) else texts.SYSTEM
        result: list[dict[str, Any] | None] = []
        for group in texts.batches(pieces):
            self._ctx.progress(len(result) / len(pieces), "Escrevendo legendas e textos")
            try:
                result += self._ask(
                    f"textos {len(result) + 1}", system, texts.show(group, language),
                    texts.SCHEMA, check=partial(_written, group=group, language=language),
                )  # fmt: skip
            except AIError as exc:
                if exc.code != "ai_refused":
                    raise
                result += [None] * len(group)
        return result

    def _path(
        self, system: str, text: str, schema: dict[str, Any], images: Sequence[bytes] = ()
    ) -> Path:
        parts = [MODEL_IDS[self._model], EFFORT, system, text, schema]
        identity = json.dumps(parts + [hashlib.sha256(image).hexdigest() for image in images])
        return self._cache / f"{hashlib.sha256(identity.encode()).hexdigest()[:32]}.json"

    def _ask[T](
        self,
        purpose: str,
        system: str,
        text: str,
        schema: dict[str, Any],
        check: Callable[[Any], T],
        images: Sequence[bytes] = (),
    ) -> T:
        path = self._path(system, text, schema, images)
        saved = read_json(path)
        if saved is not None:
            try:
                return check(saved)
            except Invalid:
                path.unlink(missing_ok=True)
        prompt = text
        for _ in range(ATTEMPTS):
            left = self._ledger.left()
            cost = _price(self._model, len(system) + len(prompt) + len(images) * IMAGE_CHARS)
            if cost > left:
                raise ClipperError(
                    "budget_reached",
                    f"Parei antes de passar do teto: restam {dollars(max(left, 0))} e o próximo "
                    f"passo pede cerca de {dollars(cost)}. Aumente o teto e rode de novo.",
                )
            call = self._ledger.open(purpose, cost)
            try:
                answer = self._provider.ask(
                    self._model, system, prompt, schema, left, self._ctx.check_cancel, images
                )
            except AIError as exc:
                self._ledger.close(call, exc.cost_usd, False)
                if exc.code != "bad_format":
                    raise
                problem = "formato inválido"
            except BaseException:
                # Cancelada no meio: o gasto real é desconhecido, então vale a estimativa.
                self._ledger.close(call, cost, False)
                raise
            else:
                self._ledger.close(call, answer.cost_usd, True)
                try:
                    result = check(answer.data)
                except Invalid as exc:
                    problem = str(exc)
                else:
                    write_json(path, answer.data)
                    self._ctx.milestone()
                    return result
            prompt = f"{text}\n\n---\nSua resposta anterior foi recusada: {problem}. Corrija."
        raise ClipperError(
            "ai_bad_answer",
            "A IA respondeu fora das regras várias vezes. Retome ou troque o modelo.",
        )


def _clock(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600}:{total // 60 % 60:02d}:{total % 60:02d}"


def _items(data: Any, key: str, schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Confere de novo o que o schema pediu: a resposta vem de fora."""
    fields = schema["properties"][key]["items"]["properties"]
    types = {"integer": int, "string": str, "boolean": bool}
    items = data.get(key) if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise Invalid("formato inválido")
    for item in items:
        if not isinstance(item, dict) or set(item) != set(fields):
            raise Invalid("campos faltando ou sobrando")
        for name, rule in fields.items():
            if type(item[name]) is not types[rule["type"]]:
                raise Invalid(f"tipo errado em {name}")
            if "enum" in rule and item[name] not in rule["enum"]:
                raise Invalid(f"valor desconhecido em {name}")
    return items


def _seen(data: Any, looks: list[plays.Look]) -> list[dict[str, Any]]:
    items = _items(data, "momentos", plays.SCHEMA)
    if sorted(x["momento"] for x in items) != list(range(1, len(looks) + 1)):
        raise Invalid(f"responda cada momento de 1 a {len(looks)} exatamente uma vez")
    result = []
    for item in items:
        n, count = item["momento"], looks[item["momento"] - 1].count
        item = {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in item.items()}
        if not 0 <= item["nota"] <= 10:
            raise Invalid("as notas vão de 0 a 10")
        if not 1 <= item["primeiro"] <= item["ultimo"] <= count:
            if item["aprovado"]:
                raise Invalid(f"o momento {n} usa quadros que não existem ou estão invertidos")
            item |= {"primeiro": 1, "ultimo": count}
        if item["aprovado"]:
            # Curto demais: ganha quadros depois ou antes. Perguntar de novo custaria outra vez.
            least = -(-prompts.MIN_SECONDS // plays.STEP)
            last = min(max(item["ultimo"], item["primeiro"] + least - 1), count)
            item |= {"primeiro": max(min(item["primeiro"], last - least + 1), 1), "ultimo": last}
            if not all(item[k] for k in ("visto", "gancho", "titulo", "parecer")):
                raise Invalid(f"o momento {n} está com texto vazio")
        result.append(item)
    return result


def _shared(a: plays.Play, b: plays.Play) -> float:
    common = min(a.end, b.end) - max(a.start, b.start)
    return max(common, 0) / min(a.end - a.start, b.end - b.start)


def _written(data: Any, group: list[texts.Piece], language: str) -> list[dict[str, Any]]:
    clips = _items(data, "cortes", texts.SCHEMA)
    captions = _items(data, "legendas", texts.SCHEMA)
    try:
        return texts.check(group, language, clips, captions)
    except texts.Problem as exc:
        raise Invalid(str(exc)) from exc


def _candidates(data: Any, block: list[Line]) -> list[Candidate]:
    low, high = block[0].id, block[-1].id
    result = []
    for item in _items(data, "trechos", prompts.FIND_SCHEMA):
        first, last = item["primeira"], item["ultima"]
        if not low <= first <= last <= high:
            raise Invalid(
                f"o trecho {first} a {last} usa linhas que não existem ou estão invertidas"
            )
        texts = {k: " ".join(item[k].split()) for k in ("gancho", "titulo", "motivo", "riscos")}
        if not (texts["gancho"] and texts["titulo"] and texts["motivo"]):
            raise Invalid(f"o trecho {first} a {last} está sem gancho, título ou motivo")
        result.append(
            Candidate(first, last, item["tipo"], texts["gancho"], texts["titulo"],
                      texts["motivo"], texts["riscos"], {})
        )  # fmt: skip
    return result


def _verdicts(
    data: Any, pool: list[Candidate], lines: dict[int, Line]
) -> list[tuple[Candidate, bool, str]]:
    items = _items(data, "candidatos", prompts.JUDGE_SCHEMA)
    if sorted(x["candidato"] for x in items) != list(range(1, len(pool) + 1)):
        raise Invalid(f"responda cada candidato de 1 a {len(pool)} exatamente uma vez")
    result = []
    for item in items:
        candidate = pool[item["candidato"] - 1]
        scores = {name: item[name] for name in prompts.SCORES}
        if not all(0 <= value <= 10 for value in scores.values()):
            raise Invalid("as notas vão de 0 a 10")
        first, last = item["primeira"], item["ultima"]
        if item["aprovado"]:
            if (
                not candidate.first
                <= first
                <= last
                <= max([candidate.last, *_after(candidate, lines)])
            ):
                raise Invalid(f"o candidato {item['candidato']} usa linhas de fora dele")
            if lines[last].end - lines[first].start < prompts.MIN_SECONDS:
                raise Invalid(f"o candidato {item['candidato']} ficou curto demais")
            # O parecer vale para o trecho final; o motivo original descrevia o de antes.
            opinion = " ".join(item["parecer"].split())
            if not opinion:
                raise Invalid("faltou o parecer")
            candidate = replace(candidate, first=first, last=last, reason=opinion)
        result.append((replace(candidate, scores=scores), item["aprovado"], item["parecer"]))
    return result


def _after(item: Candidate, lines: dict[int, Line]) -> list[int]:
    """Linhas logo depois do trecho, até onde a leitura final pode esticar."""
    start, limit = lines[item.first].start, lines[item.last].end + AFTER_SECONDS
    result = []
    for i in range(item.last + 1, len(lines) + 1):
        if lines[i].end > min(limit, start + prompts.MAX_SECONDS):
            break
        result.append(i)
    return result


def _grow(item: Candidate, lines: dict[int, Line]) -> Candidate:
    """Um momento bom de 10 s ganha as falas vizinhas em vez de ser descartado."""
    first, last = item.first, item.last
    while lines[last].end - lines[first].start < prompts.MIN_SECONDS:
        if last + 1 in lines and lines[last + 1].start - lines[last].end <= GROW_PAUSE:
            last += 1
        elif first - 1 in lines and lines[first].start - lines[first - 1].end <= GROW_PAUSE:
            first -= 1
        else:
            break
    return replace(item, first=first, last=last)


def _overlap(a: Candidate, b: Candidate, lines: dict[int, Line]) -> float:
    """Parte do trecho menor que também está no outro."""
    a0, a1, b0, b1 = (
        lines[a.first].start, lines[a.last].end, lines[b.first].start, lines[b.last].end
    )  # fmt: skip
    return max(min(a1, b1) - max(a0, b0), 0) / max(min(a1 - a0, b1 - b0), 0.001)


def _reject(item: Candidate, lines: dict[int, Line], why: str) -> dict[str, Any]:
    start, end = lines[item.first].start, lines[item.last].end
    return {"start": start, "end": end, "title": item.title, "reason": why}
