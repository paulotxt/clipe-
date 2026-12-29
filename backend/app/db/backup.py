"""Cópia de segurança: o banco e as transcrições, em um arquivo só. Sem os vídeos."""

import json
import sqlite3
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from app.core.config import Settings
from app.core.errors import ClipperError
from app.core.files import atomic_path, read_json, replace, write_json
from app.db.database import MIGRATIONS, connect, migrate, now, transaction
from app.worker.lock import WorkerLock

KEEP = 10
EVERY = timedelta(hours=24)
DIGIT = "[0-9]"
AUTO = f"clipper-{DIGIT * 4}-{DIGIT * 2}-{DIGIT * 2}-{DIGIT * 6}.db"  # Só o que o Clipper gravou.
TRANSCRIPTS = "copied_transcripts"  # Tabela que só existe dentro da cópia.
SECOND = "segunda_copia.json"  # Fora do banco: restaurar uma cópia não troca a pasta escolhida.
OWN = "Copias do Clipper"


class Restored(NamedTuple):
    aside: Path | None  # Onde ficou o banco trocado.
    transcripts: int  # Quantas faltavam e voltaram.
    failed: int  # Quantas não deu para gravar.


def folder(settings: Settings) -> Path:
    return settings.data_dir / "copias"


def newest_version() -> int:
    return max(int(file.name.split("_")[0]) for file in MIGRATIONS.glob("*.sql"))


def make(settings: Settings, target: Path) -> Path:
    """Cópia íntegra mesmo com o programa em uso."""
    file = target / f"clipper-{datetime.now():%Y-%m-%d-%H%M%S}.db"
    try:
        with atomic_path(file) as tmp, connect(settings.db_path) as db:
            copy = sqlite3.connect(tmp)
            try:
                db.backup(copy)
                copy.execute("PRAGMA journal_mode = DELETE")  # Um arquivo só, sem acompanhantes.
                _add_transcripts(settings, copy)
                _check(copy)
            finally:
                copy.close()
    except (OSError, sqlite3.OperationalError) as exc:  # Defeito no banco segue para quem chamou.
        raise ClipperError(
            "backup_failed", f"Não consegui gravar a cópia de segurança em {target}.", 500
        ) from exc
    return file


def _transcript(settings: Settings, project_id: str) -> Path:
    return settings.project_dir(project_id) / "transcript" / "transcript.json"


def _add_transcripts(settings: Settings, copy: sqlite3.Connection) -> None:
    with copy:
        copy.execute(
            f"CREATE TABLE {TRANSCRIPTS} (project_id TEXT PRIMARY KEY, data BLOB NOT NULL) STRICT"
        )
        for (project_id,) in copy.execute("SELECT project_id FROM transcripts").fetchall():
            try:
                text = _transcript(settings, project_id).read_bytes()
                json.loads(text)
            except (OSError, ValueError):  # Projeto apagado ou arquivo estragado: nada a guardar.
                continue
            copy.execute(f"INSERT INTO {TRANSCRIPTS} VALUES (?, ?)",  # noqa: S608
                         (project_id, zlib.compress(text)))  # fmt: skip


def _check(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise sqlite3.DatabaseError("cópia com defeito")


def last(target: Path) -> Path | None:
    return max(target.glob(AUTO), default=None, key=lambda file: file.name)


def made_at(file: Path) -> str:
    return datetime.fromtimestamp(file.stat().st_mtime).astimezone().isoformat()


def automatic(settings: Settings) -> None:
    """Ao abrir: uma por dia, e sempre antes de o banco mudar de formato. Guarda as 10 últimas."""
    if settings.db_path.is_file():
        _daily(settings, folder(settings))


def _daily(settings: Settings, target: Path) -> None:
    with connect(settings.db_path) as db:
        old_format = db.execute("PRAGMA user_version").fetchone()[0] < newest_version()
    found = last(target)
    if found and not old_format:
        age = datetime.now() - datetime.fromtimestamp(found.stat().st_mtime)
        if age < EVERY:
            return
    make(settings, target)
    for extra in sorted(target.glob(AUTO), key=lambda file: file.name)[:-KEEP]:
        try:
            extra.unlink(missing_ok=True)
        except OSError:  # Aberta em outro programa: sai na próxima.
            continue


def second(settings: Settings) -> dict[str, Any] | None:
    """A segunda pasta e o que houve na última vez. Não acessa a pasta: o HD pode estar parado."""
    chosen = read_json(settings.data_dir / SECOND)
    return chosen if isinstance(chosen, dict) else None


def choose_second(settings: Settings, chosen: Path) -> None:
    """Usa uma subpasta própria, para nunca misturar com os arquivos do usuário."""
    if chosen.resolve().is_relative_to(settings.data_dir.resolve()):
        raise ClipperError(
            "same_folder", "Essa pasta já é do Clipper. Escolha outra, de preferência em outro HD."
        )
    own = chosen if chosen.name == OWN else chosen / OWN
    try:
        own.mkdir(exist_ok=True)
    except OSError as exc:
        raise ClipperError("backup_failed", f"Não consegui criar a pasta {own}.", 500) from exc
    file = make(settings, own)  # Já prova que dá para gravar ali.
    write_json(settings.data_dir / SECOND, {"folder": str(own), "last": made_at(file), "error": ""})


def forget_second(settings: Settings) -> None:
    """Para de copiar. As cópias já feitas ficam onde estão."""
    (settings.data_dir / SECOND).unlink(missing_ok=True)


def automatic_second(settings: Settings) -> None:
    """Ao abrir. Se o HD estiver desligado, anota o aviso para a tela e tenta na próxima vez."""
    chosen = second(settings)
    if chosen is None or not settings.db_path.is_file():
        return
    own, error = Path(chosen["folder"]), ""
    try:
        if own.is_dir():  # Nunca criada aqui: a letra do HD pode ser de outro disco agora.
            _daily(settings, own)
            found = last(own)
            chosen["last"] = made_at(found) if found else None
        else:
            error = f"Não achei a pasta da segunda cópia de segurança: {own}. Ligue o HD."
    except ClipperError as exc:
        error = exc.message
    except OSError:
        error = f"Não consegui usar a pasta da segunda cópia de segurança: {own}."
    if error:
        error += " O Clipper tenta de novo na próxima vez que abrir."
    write_json(settings.data_dir / SECOND, chosen | {"error": error})
    if error:
        raise ClipperError("second_backup", error)


def restore(settings: Settings, file: Path) -> Restored:
    """Troca o banco pela cópia e repõe transcrições que faltam. Exige o Clipper desligado."""
    lock = WorkerLock(settings.data_dir)
    if not lock.acquire():
        raise ClipperError("in_use", "Feche o Clipper antes de restaurar uma cópia.")
    try:
        ready = settings.data_dir / "restaurando.db"
        ready.unlink(missing_ok=True)
        try:
            _copy_checked(file, ready)
            migrate(ready)
            missing = _take_transcripts(settings, ready)
            _calm(ready)
            aside = _swap(settings, ready)
            failed = sum(not _write(path, text) for path, text in missing.items())
            return Restored(aside, len(missing) - failed, failed)
        finally:
            for suffix in ("", "-wal", "-shm"):
                Path(f"{ready}{suffix}").unlink(missing_ok=True)
    finally:
        lock.release()


def _copy_checked(file: Path, ready: Path) -> None:
    if not file.is_file():
        raise ClipperError("file_not_found", "Não achei esse arquivo de cópia.")
    try:
        source = sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)
        try:
            _check(source)
            version = source.execute("PRAGMA user_version").fetchone()[0]
            source.execute("SELECT 1 FROM projects JOIN jobs LIMIT 1")
            if version > newest_version():
                raise ClipperError("newer_backup", "Esta cópia é de uma versão mais nova do "
                                   "Clipper. Atualize o programa antes.")  # fmt: skip
            target = sqlite3.connect(ready)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
    except sqlite3.Error as exc:
        raise ClipperError("bad_backup", "Este arquivo não é uma cópia válida do Clipper.") from exc


def _take_transcripts(settings: Settings, ready: Path) -> dict[Path, bytes]:
    """Tira as transcrições do banco e devolve só as que faltam no disco. Cópia antiga não tem."""
    missing: dict[Path, bytes] = {}
    with connect(ready) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (TRANSCRIPTS,)).fetchone():
            return missing
        for row in db.execute(f"SELECT project_id, data FROM {TRANSCRIPTS}").fetchall():  # noqa: S608
            path = _transcript(settings, row["project_id"])
            if not row["project_id"].isalnum() or path.exists():  # O código vira nome de pasta.
                continue
            try:
                text = zlib.decompress(row["data"])
                json.loads(text)
            except (zlib.error, ValueError):
                continue
            missing[path] = text
            db.execute(  # A pasta de dados pode ser outra agora.
                "UPDATE transcripts SET path = ? WHERE project_id = ?",
                (str(path), row["project_id"]),
            )
        db.execute(f"DROP TABLE {TRANSCRIPTS}")
        db.execute("VACUUM")
    return missing


def _write(path: Path, text: bytes) -> bool:
    try:
        with atomic_path(path) as tmp:
            tmp.write_bytes(text)
    except OSError:
        return False
    return True


def _calm(path: Path) -> None:
    """Nada do passado volta a andar sozinho.

    O que estava na fila de envio pode ter saído depois da cópia: vira dúvida, nunca reenvio.
    E uma aprovação retirada depois da cópia não pode voltar a valer: o usuário aprova de novo.
    """
    with connect(path) as db:
        with transaction(db):
            db.execute(
                """UPDATE publications SET status = 'uncertain', error_code = 'uncertain',
                       session = NULL, checks = 0, next_check_at = ?, message =
                       'O banco foi restaurado de uma cópia. Este envio pode já ter saído. '
                       || 'Confira no YouTube antes de enviar de novo.'
                   WHERE status IN ('pending', 'sending')""",
                (now(),),
            )
            db.execute("UPDATE approvals SET revoked_at = ? WHERE revoked_at IS NULL", (now(),))
            db.execute(
                """UPDATE jobs SET status = 'cancelled', finished_at = ?,
                       message = 'Parada: o banco foi restaurado de uma cópia'
                   WHERE status IN ('queued', 'running')""",
                (now(),),
            )
            db.execute("DELETE FROM worker_status")
        db.execute("PRAGMA journal_mode = DELETE")


def _swap(settings: Settings, ready: Path) -> Path | None:
    """O banco atual é guardado, não apagado, mesmo com defeito. Se a troca falha, ele volta."""
    folder(settings).mkdir(parents=True, exist_ok=True)
    aside = folder(settings) / f"trocado-{datetime.now():%Y-%m-%d-%H%M%S}.db"
    try:  # Junta ao banco o que ainda está no diário, para ele valer sozinho.
        with connect(settings.db_path) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass  # Com defeito: vai como está, com o diário ao lado.
    moved: list[tuple[Path, Path]] = []
    try:
        for suffix in ("-wal", "-shm", ""):
            now_at, goes_to = Path(f"{settings.db_path}{suffix}"), Path(f"{aside}{suffix}")
            if now_at.exists():
                replace(now_at, goes_to)
                moved.append((now_at, goes_to))
        replace(ready, settings.db_path)
    except OSError as exc:
        for now_at, goes_to in moved:
            replace(goes_to, now_at)
        raise ClipperError(
            "restore_failed", "Não consegui trocar o banco. Nada mudou. Feche o Clipper e tente "
            "de novo.",
        ) from exc  # fmt: skip
    return aside if moved else None
