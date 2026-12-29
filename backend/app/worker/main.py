"""Worker: processo separado que pega uma tarefa por vez da fila no SQLite."""

import argparse
import json
import logging
import os
import sqlite3
import sys
import threading
import time

from app.analysis.provider import ClaudeCode, Provider
from app.core.config import Settings, load_settings
from app.core.errors import Cancelled, ClipperError
from app.core.files import clean_stale_temps
from app.core.process import kill_children_on_exit
from app.db import jobs, versions
from app.db.database import connect, migrate
from app.publishing import sender
from app.transcription.transcriber import Engine, WhisperEngine
from app.worker import pipeline
from app.worker.context import JobContext
from app.worker.lock import WorkerLock

FORMAT = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("clipper.worker")


class EngineCache:
    """Mantém o modelo carregado entre tarefas."""

    def __init__(self) -> None:
        self._engine: Engine | None = None

    def __call__(self, name: str) -> Engine:
        if self._engine is None or self._engine.name != name:
            self._engine = WhisperEngine(name)
        return self._engine


def run_one(
    settings: Settings, make_engine: pipeline.EngineFactory, provider: Provider | None = None
) -> bool:
    """Processa a próxima tarefa. Devolve False se a fila está vazia."""
    with connect(settings.db_path) as db:
        job = jobs.claim(db)
    if job is None:
        return False
    folder = settings.project_dir(job["project_id"])
    clean_stale_temps(folder) if folder.exists() else None
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(folder / "logs" / "pipeline.log", encoding="utf-8")
    handler.setFormatter(FORMAT)
    project_log = logging.getLogger(f"clipper.project.{job['project_id']}")
    project_log.setLevel(logging.INFO)
    project_log.propagate = False
    project_log.addHandler(handler)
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
    with connect(settings.db_path) as db:
        jobs.finish(db, job["id"], status, message, code)
        if status == "done" and job["kind"] == "select" and job["render_json"]:
            _queue_videos(db, job)
    project_log.info("fim: %s", status)
    project_log.removeHandler(handler)
    handler.close()
    return True


def _queue_videos(db: sqlite3.Connection, job: sqlite3.Row) -> None:
    order = jobs.RenderOrder(**json.loads(job["render_json"]))
    try:
        versions.clips_to_render(db, job["project_id"], None)
        jobs.create(db, job["project_id"], order)
    except ClipperError:  # Nenhum corte escolhido, ou o usuário já pediu outra coisa.
        return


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
    (settings.data_dir / "logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.WARNING)
    handler = logging.FileHandler(settings.data_dir / "logs" / "worker.log", encoding="utf-8")
    handler.setFormatter(FORMAT)
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False

    lock = WorkerLock(settings.data_dir)
    if not lock.acquire():
        log.info("outro worker já está ligado; saindo")
        return 0
    kill_children_on_exit()
    migrate(settings.db_path)
    with connect(settings.db_path) as db:
        recovered = jobs.recover(db)
    log.info("worker ligado (pid %s), %s tarefa(s) recuperada(s)", os.getpid(), recovered)
    threading.Thread(target=_heartbeat, args=(settings,), daemon=True).start()
    if not args.until_idle:  # O comando avulso não envia nada.
        threading.Thread(target=sender.loop, args=(settings,), daemon=True).start()
    engines = EngineCache()
    try:
        while True:
            try:
                if run_one(settings, engines):
                    continue
            except sqlite3.OperationalError as exc:  # Banco ocupado por mais de 15 s.
                log.warning("banco ocupado: %s", exc)
            if args.until_idle:
                return 0
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
