import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    # O FastAPI pode abrir a conexão em uma thread e usá-la em outra, nunca nas duas ao mesmo tempo.
    db = sqlite3.connect(db_path, timeout=15, isolation_level=None, check_same_thread=False)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA journal_mode = WAL")
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def migrate(db_path: Path) -> None:
    """Aplica em ordem os arquivos NNN_nome.sql ainda não aplicados, cada um em uma transação."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as db:
        for file in sorted(MIGRATIONS.glob("*.sql")):
            number = int(file.name.split("_")[0])
            sql = file.read_text(encoding="utf-8")
            with transaction(db):
                if db.execute("PRAGMA user_version").fetchone()[0] >= number:
                    continue
                for statement in _statements(sql):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {number}")


def _statements(sql: str) -> Iterator[str]:
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            yield buffer
            buffer = ""
    if buffer.strip():
        raise ValueError("Migração com comando SQL incompleto")
