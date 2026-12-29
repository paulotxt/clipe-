"""Execução de programas externos, com cancelamento e sem processos órfãos."""

import ctypes
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from queue import Empty, Queue

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class ProcessFailed(Exception):
    def __init__(self, returncode: int, stderr: str, stdout: str = "") -> None:
        super().__init__(f"código {returncode}: {stderr[-800:]}")
        self.stdout = stdout


def run(
    args: list[str],
    check_cancel: Callable[[], None] = lambda: None,
    on_line: Callable[[str], None] = lambda line: None,
    timeout: float | None = None,
    stdin: str = "",
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> str:
    """Executa e devolve a saída. Se `check_cancel` lançar, o processo é encerrado antes."""
    deadline = time.monotonic() + timeout if timeout else None
    lines: Queue[str | None] = Queue()
    output: list[str] = []
    with tempfile.TemporaryFile() as err, tempfile.TemporaryFile() as feed:
        feed.write(stdin.encode("utf-8"))
        feed.seek(0)
        proc = subprocess.Popen(
            args,
            stdin=feed,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
            env=env,
            cwd=cwd,
        )

        def pump() -> None:
            assert proc.stdout is not None  # noqa: S101
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            while True:
                check_cancel()
                if deadline and time.monotonic() > deadline:
                    raise ProcessFailed(-1, "tempo esgotado")
                try:
                    line = lines.get(timeout=0.25)
                except Empty:
                    continue
                if line is None:
                    break
                output.append(line)
                on_line(line.strip())
            code = proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            reader.join(timeout=5)
            if proc.stdout:
                proc.stdout.close()
        if code != 0:
            err.seek(0)
            raise ProcessFailed(code, err.read().decode("utf-8", "replace"), "".join(output))
    return "".join(output)


def chunks(args: list[str], size: int, check_cancel: Callable[[], None]) -> Iterator[bytes]:
    """Lê a saída binária em blocos de tamanho fixo, sem guardar tudo na memória."""
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=err,
            creationflags=NO_WINDOW,
        )
        assert proc.stdout is not None  # noqa: S101
        try:
            while len(block := proc.stdout.read(size)) == size:
                check_cancel()
                yield block
            if proc.wait(timeout=30) != 0:
                err.seek(0)
                raise ProcessFailed(proc.returncode, err.read().decode("utf-8", "replace"))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()


def kill_children_on_exit() -> None:
    """No Windows, matar o worker não mata o FFmpeg. Um Job Object faz o sistema cuidar disso."""
    if sys.platform != "win32":
        return
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("Basic", Basic),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    info = Extended()
    info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    # O identificador fica aberto de propósito: ele fecha quando o worker termina.
    job = kernel.CreateJobObjectW(None, None)
    if (
        not job
        or not kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())
    ):
        raise ctypes.WinError(ctypes.get_last_error())
