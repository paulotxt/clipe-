"""Worker: processo separado que pega uma tarefa por vez da fila no SQLite."""

import argparse
import json
import logging
import os
import sqlite3
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.analysis.provider import ClaudeCode, Provider
from app.core.config import Settings, load_settings
from app.core.errors import Cancelled, ClipperError
from app.core.files import clean_stale_temps
from app.core.process import kill_children_on_exit
from app.db import jobs, versions
from app.db.database import connect, migrate, transaction
from app.publishing import sender
from app.transcription.transcriber import Engine, WhisperEngine
from app.worker import pipeline
from app.worker.context import JobContext
from app.worker.lock import WorkerLock

FORMAT = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
LOG_BYTES = 2 * 1024**2  # Por arquivo; fica também o anterior.
FINISH_WAITS = (1, 2, 4, 8)  # Segundos entre as tentativas de encerrar a tarefa.
log = logging.getLogger("clipper.worker")


class EngineCache:
    """Mantém o modelo carregado entre tarefas."""

    def __init__(self) -> None:
        self._engine: Engine | None = None

    def __call__(self, name: str) -> Engine:
        if self._engine is None or self._engine.name != name:
            self._engine = WhisperEngine(name)
        return self._engine


def log_file(path: Path) -> logging.Handler:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=LOG_BYTES, backupCount=1, encoding="utf-8")
    handler.setFormatter(FORMAT)
    return handler


def run_one(
    settings: Settings, make_engine: pipeline.EngineFactory, provider: Provider | None = None
) -> bool:
    """Processa a próxima tarefa. Devolve False se a fila está vazia."""
    with connect(settings.db_path) as db:
        job = jobs.claim(db)
    if job is None:
        return False
    folder = settings.project_dir(job["project_id"])
    try:
        clean_stale_temps(folder) if folder.exists() else None
        handler = log_file(folder / "logs" / "pipeline.log")
    except OSError as exc:
        log.warning("projeto %s sem gravação: %s", job["project_id"], exc)
        message = (
            "Não consegui gravar na pasta do projeto. Veja se há espaço no disco e se a pasta "
            f"permite gravação, e retome: {folder}"
        )
        _finish(settings, job, "failed", message, "folder_unwritable")
        return True
    project_log = logging.getLogger(f"clipper.project.{job['project_id']}")
    project_log.setLevel(logging.INFO)
    project_log.propagate = False
    project_log.addHandler(handler)
    try:
        _run(settings, job, project_log, make_engine, provider)
    finally:  # Aberto, ele impediria a troca do arquivo de log no Windows.
        project_log.removeHandler(handler)
        handler.close()
    return True


def _run(
    settings: Settings,
    job: sqlite3.Row,
    project_log: logging.Logger,
    make_engine: pipeline.EngineFactory,
    provider: Provider | None,
) -> None:
    ctx = JobContext(settings, job["id"], job["project_id"], project_log)
    project_log.info("início da tarefa %s (pid %s)", job["id"], os.getpid())
    try:
        status, message, code = (
            "done",
            pipeline.run(ctx, make_engine, provider or ClaudeCode(settings.data_dir / "ia")),
            None,
        )
    except Cancelled:
        status, message, code = "cancelled", "Cancelada", None
    except ClipperError as exc:
        status, message, code = "failed", exc.message, exc.code
        project_log.warning("falha prevista %s", exc.code, exc_info=exc.__cause__)
    except Exception:
        status, code = "failed", "unexpected"
        message = "Algo inesperado falhou. Tente retomar; os detalhes estão no log do projeto."
        project_log.exception("falha inesperada")
    _finish(settings, job, status, message, code)
    project_log.info("fim: %s", status)


def _finish(
    settings: Settings, job: sqlite3.Row, status: str, message: str, code: str | None
) -> None:
    """Insiste se o banco estiver ocupado: sem isto a tarefa ficaria "em andamento" para sempre."""
    for wait in (*FINISH_WAITS, None):
        try:
            with connect(settings.db_path) as db, transaction(db):
                jobs.finish(db, job["id"], status, message, code)
                if status == "done" and job["kind"] == "select" and job["render_json"]:
                    _queue_videos(db, job)
            return
        except sqlite3.OperationalError as exc:
            if wait is None:
                raise  # `work` devolve a tarefa à fila.
            log.warning("não encerrei a tarefa %s, tento de novo: %s", job["id"], exc)
            time.sleep(wait)


def _queue_videos(db: sqlite3.Connection, job: sqlite3.Row) -> None:
    order = jobs.RenderOrder(**json.loads(job["render_json"]))
    try:
        versions.clips_to_render(db, job["project_id"], None)
        jobs.create(db, job["project_id"], order)
    except ClipperError:  # Nenhum corte escolhido, ou o usuário já pediu outra coisa.
        return


def work(settings: Settings, make_engine: pipeline.EngineFactory, until_idle: bool) -> None:
    """Atende a fila. Só com a trava exclusiva: o que estiver "em andamento" aqui se perdeu."""
    lost = False
    while True:
        try:
            if lost:
                with connect(settings.db_path) as db:
                    jobs.recover(db)
                lost = False
            if run_one(settings, make_engine):
                continue
            if until_idle:
                return
        except sqlite3.OperationalError as exc:  # Banco ocupado por mais de 15 s.
            log.warning("banco ocupado: %s", exc)
            lost = True
        time.sleep(1)


def _heartbeat(settings: Settings) -> None:
    while True:
        try:
            with connect(settings.db_path) as db:
                db.execute(
                    "INSERT OR REPLACE INTO worker_status (id, pid, seen_at) VALUES (1, ?, ?)",
                    (os.getpid(), time.time()),
                )
        except Exception:
            log.exception("sinal de vida falhou")
        time.sleep(3)


def _leave_with_parent() -> None:
    """Sem isto, encerrar o Clipper à força deixaria um worker perdido trabalhando."""
    # Leitura direta: a do Python segura uma trava que derruba a saída normal deste processo.
    while os.read(sys.stdin.fileno(), 1024):
        pass
    log.info("o programa que ligou o worker foi encerrado; saindo")
    os._exit(0)  # A tarefa em andamento volta para a fila na próxima vez.


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--until-idle", action="store_true", help="sai quando a fila esvaziar")
    parser.add_argument("--with-parent", action="store_true", help="sai junto com quem o ligou")
    args = parser.parse_args()
    if args.with_parent:
        threading.Thread(target=_leave_with_parent, daemon=True).start()
    settings = load_settings()
    logging.basicConfig(level=logging.WARNING)
    lock = WorkerLock(settings.data_dir)
    if not lock.acquire():  # Outro worker já atende. O log é só dele: dois impedem a troca.
        return 0
    log.addHandler(log_file(settings.data_dir / "logs" / "worker.log"))
    log.setLevel(logging.INFO)
    log.propagate = False
    kill_children_on_exit()
    migrate(settings.db_path)
    with connect(settings.db_path) as db:
        recovered = jobs.recover(db)
    log.info("worker ligado (pid %s), %s tarefa(s) recuperada(s)", os.getpid(), recovered)
    threading.Thread(target=_heartbeat, args=(settings,), daemon=True).start()
    if not args.until_idle:  # O comando avulso não envia nada.
        threading.Thread(target=sender.loop, args=(settings,), daemon=True).start()
    try:
        work(settings, EngineCache(), args.until_idle)
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
