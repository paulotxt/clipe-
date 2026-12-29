"""Revisão: ver, editar, aprovar e rejeitar cortes. Os gatilhos do banco repetem as travas."""

import json
import sqlite3
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.analysis import lines as phrases
from app.analysis import plays, texts
from app.core.config import Settings
from app.core.errors import ClipperError
from app.core.files import read_json, sha256
from app.db import jobs, versions
from app.db.database import now, transaction
from app.editing import content, hints
from app.editing.captions import key
from app.editing.plan import clock, digest

MIN_SECONDS, MAX_SECONDS = 3, 180  # 180 s é o limite do Shorts.
AROUND = 45  # Segundos de conversa mostrados antes e depois do corte.
MAX_TAGS = 15
Row = dict[str, Any]


def get(db: sqlite3.Connection, clip_id: str) -> Row:
    row = db.execute(
        """SELECT clips.*, selections.project_id FROM clips
           JOIN selections ON selections.id = clips.selection_id
           JOIN projects ON projects.id = selections.project_id
           WHERE clips.id = ? AND deleted_at IS NULL""",
        (clip_id,),
    ).fetchone()
    if row is None:
        raise ClipperError("clip_not_found", "Corte não encontrado.", 404)
    return dict(row)


def approval(db: sqlite3.Connection, clip: Row) -> Row | None:
    """A aprovação em vigor, com os hashes do plano e dos textos refeitos agora."""
    row = db.execute(
        """SELECT approvals.*, plan_json, final_path, final_sha256
           FROM approvals JOIN clip_versions ON clip_versions.id = version_id
           WHERE approvals.clip_id = ? AND revoked_at IS NULL""",
        (clip["id"],),
    ).fetchone()
    if (
        row is None
        or digest(json.loads(row["plan_json"])) != row["plan_sha256"]
        or content.posts_sha256(clip) != row["texts_sha256"]
    ):
        return None
    return dict(row)


def outdated(clip: Row, version: sqlite3.Row | None) -> bool:
    return (
        version is None or version["clip_rev"] != clip["video_rev"] or not version["preview_path"]
    )


def view(db: sqlite3.Connection, clip: Row) -> Row:
    version, approved = versions.latest(db, clip["id"]), approval(db, clip)
    stale = outdated(clip, version)
    if clip["rejected_at"]:
        status = "rejected"
    elif approved:
        status = "exported" if approved["final_path"] else "approved"
    else:
        status = "draft" if stale else "ready"
    fell = db.execute(
        "SELECT 1 FROM approvals WHERE clip_id = ? AND revoked_at IS NOT NULL", (clip["id"],)
    ).fetchone()
    final = _url(version, "final") if version and approved else None
    version = versions.watchable(db, clip["id"])
    shown = None
    if version:
        plan = json.loads(version["plan_json"])
        frames = sum(b - a for a, b in plan["keep"])
        shown = {
            "id": version["id"],
            "number": version["number"],
            "seconds": round(float(frames / Fraction(plan["fps"])), 2),
            "preview_sha256": version["preview_sha256"],
            "preview_url": _url(version, "preview"),
            "warnings": json.loads(version["warnings_json"] or "[]"),
        }
    seconds = shown["seconds"] if shown else clip["end_s"] - clip["start_s"]
    return {
        **{k: clip[k] for k in ("id", "project_id", "position", "kind", "title", "hook",
                                "reason", "risks", "layout", "style")},
        "start": clip["start_s"],
        "end": clip["end_s"],
        "scores": json.loads(clip["scores_json"]),
        "status": status,
        "preview_outdated": stale,
        "approval_fell": bool(fell) and not approved,
        "approved_at": approved["approved_at"] if approved else None,
        "platform": _platform(seconds),
        "texts": content.posts(clip),
        "youtube_description": content.youtube_description(clip),
        "tiktok_text": content.tiktok_text(clip),
        "texts_sha256": content.posts_sha256(clip),
        "version": shown,
        "final_url": final,
    }  # fmt: skip


def _url(version: sqlite3.Row, kind: str) -> str | None:
    if not version[f"{kind}_path"]:
        return None
    return f"/api/versions/{version['id']}/{kind}?h={version[f'{kind}_sha256'][:8]}"


def _platform(seconds: float) -> Row:
    """Sugestão por regra fixa, não por previsão de alcance."""
    if seconds > 60:
        return {"name": "TikTok primeiro",
                "why": "Passa de 1 minuto: no YouTube, música de terceiros pode bloquear o "
                       "Short."}  # fmt: skip
    return {"name": "YouTube e TikTok", "why": "Tem até 1 minuto: cabe bem nas duas redes."}


def current(db: sqlite3.Connection, project_id: str) -> list[Row]:
    """Cortes da última escolha."""
    try:
        rows = versions.clips_to_render(db, project_id, None)
    except ClipperError:
        return []
    return [view(db, get(db, row["id"])) for row in rows]


def ready(db: sqlite3.Connection) -> list[Row]:
    """Aprovados com o vídeo final pronto, de todos os projetos."""
    rows = db.execute(
        """SELECT clips.id, projects.name, marked_at,
               (SELECT y.marked_at FROM youtube_marks y
                WHERE y.final_sha256 = clip_versions.final_sha256) AS youtube_mark,
               (SELECT max(marked_at) FROM tiktok_marks m WHERE m.clip_id = clips.id) AS any_mark
           FROM approvals
           JOIN clip_versions ON clip_versions.id = version_id
           LEFT JOIN tiktok_marks USING (final_sha256)
           JOIN clips ON clips.id = approvals.clip_id
           JOIN selections ON selections.id = clips.selection_id
           JOIN projects ON projects.id = selections.project_id
           WHERE revoked_at IS NULL AND deleted_at IS NULL ORDER BY approved_at DESC"""
    ).fetchall()
    found = [
        view(db, get(db, row["id"]))
        | {
            "project_name": row["name"],
            "youtube_marked_at": row["youtube_mark"],
            "tiktok_marked_at": row["marked_at"],
            "tiktok_older_marked_at": None if row["marked_at"] else row["any_mark"],
        }
        for row in rows
    ]
    return [clip for clip in found if clip["status"] == "exported"]


def detail(settings: Settings, db: sqlite3.Connection, clip_id: str) -> Row:
    """O corte com as linhas da legenda e a conversa em volta, para escolher onde cortar."""
    clip = get(db, clip_id)
    words, lines, language = _speech(settings, clip["project_id"])
    start, end = clip["start_s"], clip["end_s"]
    rows = content.complete(clip, start, end, words, lines, language)["captions"]
    version = versions.watchable(db, clip_id)
    plan = json.loads(version["plan_json"]) if version else None
    shown = []
    suggested = hints.find(words, rows[0]["first"], rows[-1]["last"], language) if rows else set()
    for row in rows:
        if not content.spoken_inside(words, row["first"], row["last"], start, end):
            continue
        begin = row["times"][0][0] if row.get("times") else words[row["first"]]["start"]
        shown.append({
            "id": row["first"],
            "text": row["text"],
            "strong": row["strong"],
            "pending": bool(row.get("pending")),
            "words": [
                {"id": i, "text": words[i]["text"].strip(), "cut": i in row.get("cut", []),
                 "hint": i in suggested}
                for i in range(row["first"], row["last"] + 1)
                if content.spoken_inside(words, i, i, start, end)
            ],
            "heard": " ".join(w["text"].strip() for w in words[row["first"] : row["last"] + 1]),
            "at": round(_moment(plan, begin), 2) if plan else None,
        })  # fmt: skip
    audio = settings.project_dir(clip["project_id"]) / "audio" / "audio.wav"
    around = []
    for line in lines:
        if line.end < start - AROUND or line.start > end + AROUND:
            continue
        first, last = line.start, line.end
        if audio.is_file():
            first, last = phrases.edges(audio, words, line.first, line.last)
        around.append({
            "id": line.id, "text": line.text, "start": first, "end": last,
            "inside": content.spoken_inside(words, line.first, line.last, start, end),
        })  # fmt: skip
    return view(db, clip) | {"captions": shown, "around": around}


def _moment(plan: Row, second: float) -> float:
    """Segundo da prévia em que se ouve o segundo dado do original."""
    rate = Fraction(plan["fps"])
    return clock(plan["keep"], rate)(max(round((second - plan["start"]) * rate), 0))


def _speech(settings: Settings, project_id: str) -> tuple[list[Row], list[phrases.Line], str]:
    path = settings.project_dir(project_id) / "transcript" / "transcript.json"
    try:
        return _read_speech(path, path.stat().st_mtime_ns)
    except (OSError, TypeError) as exc:
        raise ClipperError(
            "transcript_missing", "A transcrição sumiu. Rode a escolha de novo.", 409
        ) from exc


@lru_cache(maxsize=4)
def _read_speech(path: Path, _changed: int) -> tuple[list[Row], list[phrases.Line], str]:
    data = read_json(path)
    words = phrases.all_words(data)
    return words, phrases.build(words), data["language"] or "pt"


def edit(settings: Settings, db: sqlite3.Connection, clip_id: str, change: Row) -> Row:
    """Aplica só os campos enviados. Quem derruba a aprovação e pede prévia nova é o banco."""
    words, lines, language = _speech(settings, get(db, clip_id)["project_id"])
    with transaction(db):
        clip = get(db, clip_id)
        start = round(change["start"] if "start" in change else clip["start_s"], 3)
        end = round(change["end"] if "end" in change else clip["end_s"], 3)
        if (start, end) != (clip["start_s"], clip["end_s"]):
            _check_range(db, clip, start, end)
        extra = content.complete(clip, start, end, words, lines, language)
        if not clip["texts_json"] and not {"captions", "youtube", "tiktok"} & change.keys():
            extra = {}  # Segue sem textos próprios: nada a gravar.
        hook = clip["hook"]
        if "hook" in change:
            hook = _text(change["hook"], "gancho", texts.MAX_HOOK + 10, empty=True)
        if extra:
            extra["hook"] = hook
            for given in change.get("captions", []):
                _correct(extra["captions"], given)
            if clip["kind"] != plays.KIND:  # Uma jogada se sustenta sem fala.
                _require_speech(extra["captions"], words, start, end)
            _posts(extra, change)
        db.execute(
            """UPDATE clips SET start_s = ?, end_s = ?, hook = ?, title = ?, layout = ?,
                   style = ?, texts_json = ?, rejected_at = NULL WHERE id = ?""",
            (start, end, hook, extra["youtube"]["title"] if extra else clip["title"],
             change.get("layout", clip["layout"]), change.get("style", clip["style"]),
             _same_or_new(clip["texts_json"], extra), clip_id),
        )  # fmt: skip
        return view(db, get(db, clip_id))


def _same_or_new(old: str | None, extra: Row) -> str | None:
    """Salvar sem mudar nada não pode derrubar a aprovação por diferença de formato."""
    if not extra or (old and json.loads(old) == extra):
        return old
    return json.dumps(extra, ensure_ascii=False)


def _check_range(db: sqlite3.Connection, clip: Row, start: float, end: float) -> None:
    probe = db.execute(
        "SELECT probe_json FROM projects WHERE id = ?", (clip["project_id"],)
    ).fetchone()["probe_json"]
    total = json.loads(probe)["duration"] if probe else end
    if start < 0 or start >= total or end > total + 0.5:
        raise ClipperError("invalid_range", "O corte precisa ficar dentro do vídeo.", 422)
    if not MIN_SECONDS <= end - start <= MAX_SECONDS:
        raise ClipperError(
            "invalid_range",
            f"O corte precisa ter de {MIN_SECONDS} a {MAX_SECONDS} segundos.",
            422,
        )


def _correct(rows: list[Row], given: Row) -> None:
    row = next((r for r in rows if r["first"] == given["id"]), None)
    if row is None:
        raise ClipperError("caption_not_found", "Esta linha da legenda não existe mais.", 409)
    if "cut" in given:
        cut = sorted(set(given["cut"]))
        if cut and not row["first"] <= cut[0] <= cut[-1] <= row["last"]:
            raise ClipperError("caption_not_found", "Esta palavra não é desta linha.", 409)
        row.pop("cut", None)
        if cut:
            row["cut"] = cut
    text = _text(given["text"], "linha da legenda", 300, empty=True)
    if text != row["text"]:
        # A correção do usuário vale mesmo que não se pareça com o que foi ouvido.
        row["text"], row["edited"] = text, True
        row.pop("pending", None)
    strong = key(given["strong"] if "strong" in given else row["strong"])
    row["strong"] = next((w for w in text.split() if strong and key(w) == strong), "")


def _require_speech(rows: list[Row], words: list[Row], start: float, end: float) -> None:
    out = {i for row in rows for i in row.get("cut", [])}
    inside = [i for row in rows for i in range(row["first"], row["last"] + 1)
              if content.spoken_inside(words, i, i, start, end)]  # fmt: skip
    if out and out.issuperset(inside):
        raise ClipperError(
            "nothing_left", "Sobrou nada: deixe pelo menos uma palavra no corte.", 422
        )


def _posts(extra: Row, change: Row) -> None:
    youtube, tiktok = change.get("youtube"), change.get("tiktok")
    if youtube:
        extra["youtube"] = {
            "title": _text(youtube["title"], "título", texts.MAX_TITLE),
            "description": _text(youtube["description"], "descrição", 4000, True, True),
            "hashtags": texts.hashtags(youtube["hashtags"], MAX_TAGS),
        }
        whole = " ".join([extra["youtube"]["description"], *extra["youtube"]["hashtags"]])
        if len(whole.encode()) > 5000:
            raise ClipperError("text_too_long", "A descrição do YouTube ficou longa demais.", 422)
    if tiktok:
        extra["tiktok"] = {
            "caption": _text(tiktok["caption"], "legenda do TikTok", 2000, True, True),
            "hashtags": texts.hashtags(tiktok["hashtags"], MAX_TAGS),
        }


def _text(value: str, name: str, limit: int, empty: bool = False, multiline: bool = False) -> str:
    if multiline:
        text = "\n".join(texts.clean(line) for line in value.strip().splitlines())
    else:
        text = texts.clean(value)
    if not text and not empty:
        raise ClipperError("text_missing", f"O campo {name} não pode ficar vazio.", 422)
    if len(text) > limit:
        raise ClipperError("text_too_long", f"O campo {name} aceita até {limit} letras.", 422)
    return text


def approve(db: sqlite3.Connection, clip_id: str, seen: Row) -> Row:
    """`seen` é a versão e os hashes que estavam na tela. Se algo mudou, recusa."""
    changed = ClipperError(
        "clip_changed", "O corte mudou depois que você abriu. Assista de novo e aprove.", 409
    )
    clip, version = get(db, clip_id), versions.latest(db, clip_id)
    if clip["rejected_at"]:
        raise ClipperError(
            "rejected", 'Este corte está rejeitado. Clique em "Voltar a revisar".', 409
        )
    if version is None or outdated(clip, version):
        raise ClipperError("preview_outdated", "Gere a prévia e assista antes de aprovar.", 409)
    if sha256(Path(version["preview_path"])) != version["preview_sha256"]:
        raise ClipperError(
            "preview_changed", "O arquivo da prévia sumiu ou mudou. Gere a prévia de novo.", 409
        )
    with transaction(db):
        clip = get(db, clip_id)
        if (version["id"], version["preview_sha256"], content.posts_sha256(clip)) != (
            seen["version_id"], seen["preview_sha256"], seen["texts_sha256"],
        ):  # fmt: skip
            raise changed
        if approval(db, clip) is None:
            _revoke(db, clip_id)
            try:
                db.execute(
                    """INSERT INTO approvals (clip_id, version_id, preview_sha256, plan_sha256,
                           source_sha256, texts_sha256, approved_at) VALUES (?,?,?,?,?,?,?)""",
                    (clip_id, version["id"], version["preview_sha256"],
                     digest(json.loads(version["plan_json"])), version["source_sha256"],
                     content.posts_sha256(clip), now()),
                )  # fmt: skip
            except sqlite3.IntegrityError as exc:
                raise changed from exc
        return view(db, get(db, clip_id))


def _revoke(db: sqlite3.Connection, clip_id: str) -> None:
    db.execute(
        "UPDATE approvals SET revoked_at = ? WHERE clip_id = ? AND revoked_at IS NULL",
        (now(), clip_id),
    )


def reject(db: sqlite3.Connection, clip_id: str) -> Row:
    get(db, clip_id)
    db.execute("UPDATE clips SET rejected_at = ? WHERE id = ?", (now(), clip_id))
    return view(db, get(db, clip_id))


def reopen(db: sqlite3.Connection, clip_id: str) -> Row:
    """Tira a aprovação ou a rejeição."""
    get(db, clip_id)
    with transaction(db):
        db.execute("UPDATE clips SET rejected_at = NULL WHERE id = ?", (clip_id,))
        _revoke(db, clip_id)
    return view(db, get(db, clip_id))


def export(db: sqlite3.Connection, clip_id: str) -> str:
    clip = get(db, clip_id)
    if approval(db, clip) is None:
        raise ClipperError("not_approved", "Aprove o corte antes de gerar o vídeo final.", 409)
    order = jobs.RenderOrder("final", clip=clip_id, approved=True)
    return jobs.create(db, clip["project_id"], order)


def export_all(db: sqlite3.Connection, project_id: str) -> str:
    """Uma tarefa só para todos os aprovados que ainda não têm o vídeo final."""
    if not any(clip["status"] == "approved" for clip in current(db, project_id)):
        raise ClipperError("not_approved", "Não há corte aprovado esperando o vídeo final.", 409)
    return jobs.create(db, project_id, jobs.RenderOrder("final", approved=True))


def file(db: sqlite3.Connection, version_id: str, kind: str) -> Path:
    row = db.execute("SELECT * FROM clip_versions WHERE id = ?", (version_id,)).fetchone()
    if row and kind == "final":
        approved = approval(db, get(db, row["clip_id"]))
        if approved is None or approved["version_id"] != version_id:
            raise ClipperError("not_approved", "Aprove o corte para baixar o vídeo final.", 409)
    path = Path(row[f"{kind}_path"]) if row and row[f"{kind}_path"] else None
    if path is None or not path.is_file():
        raise ClipperError("file_not_found", "O arquivo sumiu. Gere o vídeo de novo.", 404)
    return path
