"""Etapas: ingestão, áudio, transcrição e escolha dos cortes. Todas reaproveitam o já feito."""

import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from typing import Any

from app import sources
from app.analysis import lines as phrases
from app.analysis import plays, selector, texts
from app.analysis.prompts import MAX_CLIPS
from app.analysis.provider import AIError, Provider
from app.core import media
from app.core.errors import ClipperError
from app.core.files import atomic_path, read_json, sha256, write_json
from app.db import jobs, projects, review, selections, versions
from app.db.database import connect, now
from app.editing import captions, content
from app.editing import plan as editing
from app.render import checks, exporter
from app.transcription import transcriber
from app.worker.context import JobContext

EngineFactory = Callable[[str], transcriber.Engine]


def run(ctx: JobContext, make_engine: EngineFactory, provider: Provider) -> str:
    with connect(ctx.settings.db_path) as db:
        job = jobs.get(db, ctx.job_id)
    if job["kind"] == "render":
        return _render(ctx, job)
    selecting = job["kind"] == "select"
    project = _ingest(ctx)
    model = transcriber.choose_model(ctx.settings.whisper_model)
    key = transcriber.cache_key(project["source_sha256"], model, project["language"])
    target = ctx.dir / "transcript" / "transcript.json"

    data = _reuse(ctx, key)
    if data is None:
        audio = _audio(ctx, project)
        ctx.stage(
            "transcrição", 0.12, 0.85 if selecting else 1.0, "Carregando o modelo de transcrição"
        )
        ctx.check_cancel()
        parts = ctx.dir / "transcript" / f"parts-{key[:16]}"
        data = transcriber.transcribe_file(
            audio, parts, make_engine(model), project["language"], ctx
        )
        data["cache_key"] = key
        write_json(target, data)
        shutil.rmtree(parts, ignore_errors=True)
    elif read_json(target) != data:
        write_json(target, data)
    words = _register(ctx, key, target, data)
    if selecting:
        return _select(ctx, project, job, data, make_engine, provider)
    if not words:
        return "Concluído, mas não encontrei fala neste vídeo."
    return f"Transcrição pronta: {words} palavras."


def _select(
    ctx: JobContext,
    project: sqlite3.Row,
    job: sqlite3.Row,
    transcript: dict[str, Any],
    make_engine: EngineFactory,
    provider: Provider,
) -> str:
    audio = _audio(ctx, project)
    words = phrases.all_words(transcript)
    lines = phrases.build(words)
    model, budget = job["ai_model"], job["ai_budget_usd"]
    ledger = selections.JobLedger(ctx.settings.db_path, ctx.job_id, model, budget)
    # A resposta depende só do conteúdo enviado: serve a projetos do mesmo vídeo e nome.
    cache = ctx.settings.data_dir / "ia" / "respostas"
    chooser = selector.Selector(provider, model, cache, ledger, ctx, project["name"])
    source = Path(project["source_path"])
    seconds = json.loads(project["probe_json"])["duration"]
    starts: list[float] = []
    if job["plays"]:
        ctx.stage("jogadas", 0.85, 0.86, "Medindo o som e o movimento do vídeo")
        starts = plays.where(source, audio, lines, seconds, ctx)
    cost = chooser.estimate(lines, len(starts))
    ctx.stage("análise", 0.86, 0.91, f"Estimativa da IA: US$ {cost:.2f}, teto US$ {budget:.2f}")
    with connect(ctx.settings.db_path) as db:
        db.execute("UPDATE jobs SET ai_estimate_usd = ? WHERE id = ?", (cost, ctx.job_id))
    if cost > ledger.left():
        raise ClipperError(
            "over_budget",
            f"Não comecei: a estimativa é de US$ {cost:.2f} e restam US$ {ledger.left():.2f} do "
            "teto. Aumente o teto ou escolha um modelo mais econômico.",
        )
    result = chooser.run(lines)
    note = result.note
    action: list[plays.Play] = []
    if job["plays"]:
        action, missed, told = _plays(ctx, chooser, source, starts, lines, seconds)
        note += f" {told}"
        result, action = _join(result, action, missed, {x.id: x for x in lines})
    language = transcript["language"] or project["language"] or "pt"
    pieces = [
        texts.Piece(c.title, c.hook, [x for x in lines if c.first <= x.id <= c.last])
        for c in result.clips
    ]
    heard: list[dict[str, Any]] = []
    better = transcriber.better_model(transcript["model"])
    unheard = bool(better) and not transcriber.is_downloaded(better or "")
    if better and pieces and not unheard:
        heard = _listen_again(ctx, audio, pieces, make_engine(better), language)
        pieces = [replace(p, again=h["text"]) for p, h in zip(pieces, heard, strict=True)]
    ctx.stage("textos", 0.98, 1.0, "Escrevendo legendas e textos")
    written = chooser.write(pieces, language)
    if unheard:
        note += f" Legendas sem segunda escuta: o modelo {better} não está neste computador."
    if None in written:
        note += " A IA recusou escrever os textos de alguns cortes: eles usam a fala original."
    by_id = {line.id: line for line in lines}
    clips = []
    for i, (clip, extra) in enumerate(zip(result.clips, written, strict=True)):
        first, last = by_id[clip.first].first, by_id[clip.last].last
        start, end = phrases.edges(audio, words, first, last)
        text = " ".join(w["text"].strip() for w in words[first : last + 1])
        if extra and heard:
            times = captions.retime(words[first : last + 1], heard[i]["words"])
            for line in extra["captions"]:
                line["times"] = times[line["first"] - first : line["last"] - first + 1]
        clips.append(
            {"start": start, "end": end, "kind": clip.kind,
             "title": extra["youtube"]["title"] if extra else clip.title,
             "hook": extra["hook"] if extra else clip.hook,
             "reason": clip.reason, "risks": clip.risks, "scores": clip.scores,
             "text": text, "texts": extra}
        )  # fmt: skip
    clips += _write_plays(chooser, action, lines, language)
    with connect(ctx.settings.db_path) as db:
        selections.save(db, job, transcript["cache_key"], note, result.rejected, clips)
        used = selections.spent(db, ctx.job_id)
    ctx.log.info("análise: %s cortes, equivalente a US$ %.4f", len(clips), used)
    return f"{note} Uso da IA: equivalente a US$ {used:.2f}."


def _plays(
    ctx: JobContext,
    chooser: selector.Selector,
    source: Path,
    starts: list[float],
    lines: list[phrases.Line],
    seconds: float,
) -> tuple[list[plays.Play], list[dict[str, Any]], str]:
    ctx.stage("jogadas", 0.91, 0.93, "Olhando os momentos com pouca fala")
    looks = []
    for i, start in enumerate(starts):
        ctx.progress(i / len(starts), f"Separando quadros: momento {i + 1} de {len(starts)}")
        if look := plays.look(source, start, lines, seconds, ctx):
            looks.append(look)
    if not looks:
        return [], [], "Não achei momentos sem fala para olhar."
    ctx.progress(1, f"A IA está olhando {len(looks)} momentos sem fala")
    try:
        good, missed = chooser.see(looks, lines, seconds)
    except AIError as exc:
        if exc.code != "ai_refused":
            raise
        return [], [], "A IA recusou olhar os momentos sem fala."
    return good, missed, f"Jogadas sem fala: {len(good)} de {len(looks)} momentos olhados."


def _join(
    result: selector.Selection,
    action: list[plays.Play],
    missed: list[dict[str, Any]],
    by_id: dict[int, phrases.Line],
) -> tuple[selector.Selection, list[plays.Play]]:
    """A jogada que repete uma fala escolhida sai. As outras tomam o lugar das últimas falas."""
    spans = [(by_id[c.first].start, by_id[c.last].end) for c in result.clips]
    rejected = [*result.rejected, *missed]
    fresh = []
    for play in action:
        length = play.end - play.start
        if any(min(b, play.end) - max(a, play.start) > 0.2 * min(b - a, length) for a, b in spans):
            rejected.append({"start": play.start, "end": play.end, "title": play.title,
                             "reason": "O mesmo momento já foi escolhido pela fala."})  # fmt: skip
        else:
            fresh.append(play)
    room = MAX_CLIPS - len(fresh)
    for clip, (a, b) in list(zip(result.clips, spans, strict=True))[room:]:
        rejected.append({"start": a, "end": b, "title": clip.title,
                         "reason": "Bom, mas deu lugar a uma jogada."})  # fmt: skip
    return replace(result, clips=result.clips[:room], rejected=rejected), fresh


def _write_plays(
    chooser: selector.Selector,
    action: list[plays.Play],
    lines: list[phrases.Line],
    language: str,
) -> list[dict[str, Any]]:
    said = [[x for x in lines if p.start <= x.start and x.end <= p.end] for p in action]
    pieces = [texts.Piece(p.title, p.hook, own, seen=p.seen)
              for p, own in zip(action, said, strict=True)]  # fmt: skip
    return [
        {"start": play.start, "end": play.end, "kind": plays.KIND,
         "title": extra["youtube"]["title"] if extra else play.title,
         "hook": extra["hook"] if extra else play.hook,
         "reason": play.reason, "risks": plays.RISK, "scores": {"jogada": play.score},
         "text": " ".join(x.text for x in own) or play.seen, "texts": extra}
        for play, own, extra in zip(action, said, chooser.write(pieces, language), strict=True)
    ]  # fmt: skip


def _listen_again(
    ctx: JobContext,
    audio: Path,
    pieces: list[texts.Piece],
    engine: transcriber.Engine,
    language: str,
) -> list[dict[str, Any]]:
    ctx.stage("segunda escuta", 0.93, 0.98, "Ouvindo de novo os trechos escolhidos")
    result = []
    for i, piece in enumerate(pieces):
        ctx.progress(i / len(pieces), f"Ouvindo de novo o corte {i + 1} de {len(pieces)}")
        result.append(transcriber.listen_again(
            audio, piece.lines[0].start, piece.lines[-1].end, ctx.dir / "transcript" / "de-novo",
            engine, language,
        ))  # fmt: skip
    return result


SOURCE_CHANGED = ClipperError(
    "source_changed",
    "O vídeo original mudou depois da escolha dos cortes. Escolha os cortes de novo.",
)


def _render(ctx: JobContext, job: sqlite3.Row) -> str:
    """Gera os vídeos um a um. O que já está pronto e intacto é pulado."""
    order = json.loads(job["render_json"])
    quality = order["quality"]
    project = _ingest(ctx)
    source = Path(project["source_path"])
    transcript = read_json(ctx.dir / "transcript" / "transcript.json")
    if transcript is None:
        raise ClipperError("transcript_missing", "A transcrição sumiu. Rode a escolha de novo.")
    words = phrases.all_words(transcript)
    lines = phrases.build(words)
    language = transcript["language"] or project["language"] or "pt"
    audio = _audio(ctx, project)
    info = media.probe(source)
    make = Maker(ctx, project, source, info, audio, words, lines, language, transcript["model"])
    if order.get("pending"):
        return _refresh(ctx, make, order)
    with connect(ctx.settings.db_path) as db:
        if order.get("clip"):
            clips = [review.get(db, order["clip"])]
        else:
            found = versions.clips_to_render(db, ctx.project_id, order["position"])
            clips = [dict(row) for row in found]
            if order.get("approved"):
                clips = [clip for clip in clips if review.approval(db, clip)]
        _set_look(db, clips, order)
    for i, clip in enumerate(clips):
        make.run(clip["id"], quality, i, len(clips), order.get("approved", False))
    kind = "Prévia" if quality == "preview" else "Vídeo final"
    return (
        f"{kind} de {len(clips)} corte(s) na vertical."
        if len(clips) > 1
        else f"{kind} na vertical."
    )


def _set_look(db: sqlite3.Connection, clips: list[dict[str, Any]], order: dict[str, Any]) -> None:
    for clip in clips:
        db.execute(
            "UPDATE clips SET layout = ?, style = ? WHERE id = ?",
            (order["layout"] or clip["layout"], order["style"] or clip["style"], clip["id"]),
        )


def _refresh(ctx: JobContext, make: "Maker", order: dict[str, Any]) -> str:
    """Refaz as prévias desatualizadas. Olha de novo a cada volta: o usuário pode editar outro."""
    done = 0
    with connect(ctx.settings.db_path) as db:
        _set_look(db, review.current(db, ctx.project_id), order)
    while True:
        with connect(ctx.settings.db_path) as db:
            waiting = [c for c in review.current(db, ctx.project_id)
                       if c["preview_outdated"] and c["status"] != "rejected"]  # fmt: skip
        if not waiting:
            return f"Prévias prontas: {done}." if done else "As prévias já estavam em dia."
        make.run(waiting[0]["id"], "preview", done, done + len(waiting))
        done += 1


@dataclass(frozen=True)
class Maker:
    """Gera os vídeos dos cortes de um projeto. O que já está pronto e intacto é pulado."""

    ctx: JobContext
    project: sqlite3.Row
    source: Path
    info: media.Probe
    audio: Path
    words: list[dict[str, Any]]
    lines: list[phrases.Line]
    language: str
    model: str

    def run(
        self, clip_id: str, quality: str, index: int, total: int, only_approved: bool = False
    ) -> None:
        ctx = self.ctx
        begin, size = 0.12 + 0.88 * index / total, 0.88 / total
        ctx.stage("vídeo", begin, begin + size * 0.4, f"Corte {index + 1} de {total}")
        with connect(ctx.settings.db_path) as db:
            clip = review.get(db, clip_id)
            approval = review.approval(db, clip)
            version = versions.latest(db, clip_id)
        if only_approved and not approval:
            raise ClipperError(
                "not_approved", "O corte mudou depois de aprovado. Assista e aprove de novo.", 409
            )
        if approval and version:  # O aprovado sai do mesmo plano que o usuário assistiu.
            plan = json.loads(version["plan_json"])
            if plan["source_sha256"] != self.project["source_sha256"]:
                raise SOURCE_CHANGED
        else:
            self._require_same_transcript(clip)
            plan = self._plan(clip, json.loads(version["plan_json"]) if version else {})
            with connect(ctx.settings.db_path) as db:
                version = versions.add(db, clip_id, plan, clip["video_rev"])
        _write_post(ctx.dir / "cortes", clip)
        path = version[f"{quality}_path"]
        if path and sha256(Path(path)) == version[f"{quality}_sha256"]:
            ctx.log.info("corte %s já pronto", clip["position"])
            return
        ctx.stage("vídeo", begin + size * 0.4, begin + size, f"Gerando {index + 1} de {total}")
        suffix = "previa" if quality == "preview" else "final"
        name = f"{_base_name(clip)} v{version['number']} {suffix} {clip_id[:4]}.mp4"
        target = ctx.dir / "cortes" / name
        try:
            exporter.render(self.source, self.info, plan, quality, target, ctx)
        except OSError as exc:
            raise ClipperError(
                "output_unwritable",
                "Não consegui gravar o vídeo. Veja se há espaço no disco e se a pasta de "
                f"dados permite gravação: {target.parent}",
            ) from exc
        _require_unchanged(self.project)
        seconds = float(sum(b - a for a, b in plan["keep"]) / Fraction(plan["fps"]))
        warnings = checks.warnings(target, seconds, plan["loudness_lufs"], ctx)
        with connect(ctx.settings.db_path) as db:
            versions.set_file(db, version["id"], quality, target, sha256(target) or "", warnings)
        ctx.milestone()

    def _require_same_transcript(self, clip: dict[str, Any]) -> None:
        with connect(self.ctx.settings.db_path) as db:
            chosen = db.execute(
                "SELECT transcript_key FROM selections WHERE id = ?", (clip["selection_id"],)
            ).fetchone()
        if chosen["transcript_key"] != transcriber.cache_key(
            self.project["source_sha256"], self.model, self.project["language"]
        ):
            raise SOURCE_CHANGED

    def _plan(self, clip: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
        start, end = clip["start_s"], clip["end_s"]
        said = content.complete(clip, start, end, self.words, self.lines, self.language)
        removed = content.removed(said["captions"], self.words, self.audio, start, end)
        if old and _same_cut(old, clip, self.project["source_sha256"], removed):
            plan = old
        else:
            plan = editing.build(self.source, self.project["source_sha256"], self.info,
                                 self.audio, self.words, start, end, clip["layout"],
                                 self.ctx, removed, play=clip["kind"] == plays.KIND)  # fmt: skip
        translated = bool(clip["texts_json"]) and not texts.is_portuguese(said["language"])
        data = captions.build(
            clip["style"], clip["hook"], said["captions"], translated, self.words, plan["start"],
            plan["frames"], Fraction(plan["fps"]),
        )  # fmt: skip
        return {**plan, "style": clip["style"], "language": self.language, "captions": data}


def _write_post(folder: Path, clip: dict[str, Any]) -> None:
    """Textos prontos para copiar na hora de publicar. Só o último de cada corte fica."""
    if not clip["texts_json"]:
        return
    said = content.posts(clip)
    youtube = said["youtube"]
    ending = f" {clip['id'][:4]} textos.txt"
    target = folder / f"{_base_name(clip)}{ending}"
    with atomic_path(target) as tmp:
        tmp.write_text(
            f"YOUTUBE\n\n{youtube['title']}\n\n{youtube['description']}\n\n"
            f"{' '.join(youtube['hashtags'])}\n\n\nTIKTOK\n\n{content.tiktok_text(clip)}\n",
            encoding="utf-8",
        )
    for old in folder.glob(f"*{ending}"):
        if old != target:
            old.unlink(missing_ok=True)


def _base_name(clip: dict[str, Any]) -> str:
    return f"{clip['position']:02d} {_file_name(clip['title'])}"


def _same_cut(
    plan: dict[str, Any],
    clip: dict[str, Any],
    source_sha256: str,
    removed: list[tuple[float, float]],
) -> bool:
    """Corte e enquadramento continuam valendo? Trocar só o estilo não procura rostos de novo."""
    return bool(
        plan["version"] == editing.VERSION
        and plan["source_sha256"] == source_sha256
        and plan["layout"] == clip["layout"]
        and plan.get("removed", []) == [list(cut) for cut in removed]
        and (plan["start"], plan["end"]) == (clip["start_s"], clip["end_s"])
    )


def _file_name(title: str) -> str:
    """Só letras, números e espaço: vale em qualquer sistema e em qualquer comando."""
    clean = "".join(c if c.isalnum() or c == " " else " " for c in title)
    return " ".join(clean.split())[:50].strip() or "corte"


def _ingest(ctx: JobContext) -> sqlite3.Row:
    ctx.stage("ingestão", 0.0, 0.06, "Preparando o vídeo")
    with connect(ctx.settings.db_path) as db:
        project = projects.get(db, ctx.project_id)
    if project["source_sha256"] and _unchanged(project):
        ctx.log.info("ingestão reaproveitada")
        return project

    adapter = next(a for a in sources.adapters(ctx.settings) if a.kind == project["source_kind"])
    path = adapter.acquire(project["source_ref"], ctx.dir / "source", ctx)
    try:
        info = media.probe(path)
    except ClipperError:
        if adapter.kind == "url":  # Cópia nossa e inútil: ao retomar, baixa de novo.
            path.unlink(missing_ok=True)
        raise
    stat = path.stat()
    digest = hashlib.sha256()
    read = 0
    try:
        with path.open("rb") as file:
            while chunk := file.read(4 * 1024 * 1024):
                digest.update(chunk)
                read += len(chunk)
                ctx.progress(read / stat.st_size, "Conferindo o vídeo")
    except OSError as exc:
        raise ClipperError(
            "read_failed", "Não consegui ler o vídeo até o fim. Confira o HD e retome."
        ) from exc
    with connect(ctx.settings.db_path) as db:
        db.execute(
            """UPDATE projects SET source_path = ?, source_size = ?, source_mtime_ns = ?,
                   source_sha256 = ?, probe_json = ? WHERE id = ?""",
            (str(path), stat.st_size, stat.st_mtime_ns, digest.hexdigest(),
             json.dumps(info.as_dict()), ctx.project_id),
        )  # fmt: skip
        project = projects.get(db, ctx.project_id)
    _require_unchanged(project)
    return project


def _unchanged(project: sqlite3.Row) -> bool:
    try:
        stat = Path(project["source_path"]).stat()
    except OSError:
        return False
    same = (stat.st_size, stat.st_mtime_ns) == (project["source_size"], project["source_mtime_ns"])
    return same


def _require_unchanged(project: sqlite3.Row) -> None:
    if not _unchanged(project):
        raise ClipperError(
            "source_changed",
            "O vídeo mudou ou sumiu durante o processamento. "
            "Espere a cópia ou exportação terminar e retome.",
        )


def _audio(ctx: JobContext, project: sqlite3.Row) -> Path:
    ctx.stage("áudio", 0.06, 0.12, "Extraindo o áudio")
    target = ctx.dir / "audio" / "audio.wav"
    mark = target.with_suffix(".json")
    wanted = {"source": project["source_sha256"], "version": 1}
    if target.is_file() and read_json(mark) == {**wanted, "size": target.stat().st_size}:
        ctx.log.info("áudio reaproveitado")
        return target
    _require_unchanged(project)
    info = media.Probe(**json.loads(project["probe_json"]))
    media.extract_audio(Path(project["source_path"]), target, info, ctx)
    _require_unchanged(project)
    write_json(mark, {**wanted, "size": target.stat().st_size})
    return target


def _reuse(ctx: JobContext, key: str) -> dict[str, Any] | None:
    """Mesmo conteúdo, modelo e parâmetros: serve a transcrição de qualquer projeto."""
    with connect(ctx.settings.db_path) as db:
        rows = db.execute("SELECT path FROM transcripts WHERE cache_key = ?", (key,)).fetchall()
    for row in rows:
        data = read_json(Path(row["path"]))
        if isinstance(data, dict) and data.get("cache_key") == key:
            ctx.log.info("transcrição reaproveitada")
            return data
    return None


def _register(ctx: JobContext, key: str, path: Path, data: dict[str, Any]) -> int:
    words = sum(len(s["words"]) for s in data["segments"])
    with connect(ctx.settings.db_path) as db:
        db.execute(
            """INSERT INTO transcripts
                   (project_id, cache_key, path, language, model, word_count, created_at)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT (project_id) DO UPDATE SET cache_key = excluded.cache_key,
                   path = excluded.path, language = excluded.language, model = excluded.model,
                   word_count = excluded.word_count, created_at = excluded.created_at""",
            (ctx.project_id, key, str(path), data["language"], data["model"], words, now()),
        )
    return words
