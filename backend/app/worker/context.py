import logging
import time
from pathlib import Path

from app.core.config import Settings
from app.core.errors import Cancelled
from app.db import jobs
from app.db.database import connect


class JobContext:
    """O que uma etapa pode fazer com a tarefa: relatar progresso e saber se foi cancelada."""

    def __init__(
        self, settings: Settings, job_id: str, project_id: str, log: logging.Logger
    ) -> None:
        self.settings = settings
        self.job_id = job_id
        self.project_id = project_id
        self.log = log
        self._stage = ""
        self._range = (0.0, 0.0)
        self._last_write = 0.0
        self._last_check = 0.0

    @property
    def dir(self) -> Path:
        return self.settings.project_dir(self.project_id)

    def stage(self, name: str, start: float, end: float, message: str) -> None:
        self._stage, self._range = name, (start, end)
        self.log.info("etapa %s: %s", name, message)
        self._write(start, message)

    def progress(self, fraction: float, message: str) -> None:
        """`fraction` é a parte concluída da etapa atual, de 0 a 1."""
        self.check_cancel()
        if time.monotonic() - self._last_write >= 0.5:
            start, end = self._range
            self._write(start + (end - start) * min(max(fraction, 0.0), 1.0), message)

    def milestone(self) -> None:
        with connect(self.settings.db_path) as db:
            db.execute("UPDATE jobs SET interruptions = 0 WHERE id = ?", (self.job_id,))

    def check_cancel(self) -> None:
        if time.monotonic() - self._last_check < 0.4:
            return
        self._last_check = time.monotonic()
        with connect(self.settings.db_path) as db:
            if jobs.get(db, self.job_id)["cancel_requested"]:
                raise Cancelled

    def _write(self, value: float, message: str) -> None:
        with connect(self.settings.db_path) as db:
            jobs.update(db, self.job_id, self._stage, value, message)
        self._last_write = time.monotonic()
