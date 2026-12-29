"""Cópia de segurança do banco: projetos, textos, aprovações, envios e números. Sem os vídeos."""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from app.core.config import Settings
from app.core.errors import ClipperError
from app.core.files import atomic_path, replace
from app.db.database import MIGRATIONS, connect, migrate, now, transaction
from app.worker.lock import WorkerLock

KEEP = 10
EVERY = timedelta(hours=24)
AUTO = "clipper-*.db"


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
                _check(copy)
            finally:
                copy.close()
    except (OSError, sqlite3.OperationalError) as exc:  # Defeito no banco segue para quem chamou.
        raise ClipperError(
            "backup_failed", f"Não consegui gravar a cópia de segurança em {target}.", 500
        ) from exc
    return file


def _check(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise sqlite3.DatabaseError("cópia com defeito")


def last(settings: Settings) -> Path | None:
    return max(folder(settings).glob(AUTO), default=None, key=lambda file: file.name)


def automatic(settings: Settings) -> None:
    """Ao abrir: uma por dia, e sempre antes de o banco mudar de formato. Guarda as 10 últimas."""
    if not settings.db_path.is_file():
        return
    with connect(settings.db_path) as db:
        old_format = db.execute("PRAGMA user_version").fetchone()[0] < newest_version()
    found = last(settings)
    if found and not old_format:
        age = datetime.now() - datetime.fromtimestamp(found.stat().st_mtime)
        if age < EVERY:
            return
    make(settings, folder(settings))
    for extra in sorted(folder(settings).glob(AUTO), key=lambda file: file.name)[:-KEEP]:
        try:
            extra.unlink(missing_ok=True)
        except OSError:  # Aberta em outro programa: sai na próxima.
            continue


def restore(settings: Settings, file: Path) -> Path | None:
    """Troca o banco pela cópia e devolve onde ficou o banco trocado. Exige o Clipper desligado."""
    lock = WorkerLock(settings.data_dir)
    if not lock.acquire():
        raise ClipperError("in_use", "Feche o Clipper antes de restaurar uma cópia.")
    try:
        ready = settings.data_dir / "restaurando.db"
        ready.unlink(missing_ok=True)
        try:
            _copy_checked(file, ready)
            migrate(ready)
            _calm(ready)
            return _swap(settings, ready)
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
