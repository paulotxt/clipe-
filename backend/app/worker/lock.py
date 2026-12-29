"""Trava do sistema operacional: só um worker por pasta de dados. Ela some se o processo morrer."""

import sys
from pathlib import Path
from typing import BinaryIO


class WorkerLock:
    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "worker.lock"
        self._file: BinaryIO | None = None

    def acquire(self) -> bool:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        file = self._path.open("a+b")
        file.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            return False
        self._file = file
        return True

    def release(self) -> None:
        if self._file:
            self._file.close()
            self._file = None
