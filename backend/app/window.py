"""O Clipper como programa do Windows: janela própria pelo Edge, que já vem no sistema."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from app.core.config import ROOT, load_settings
from app.core.errors import ClipperError

CACHE_BYTES = 50 * 1024**2  # Limite do cache de páginas e vídeos.
CACHES = (  # Só o que o Edge refaz sozinho. Preferências e dados da tela ficam em outros lugares.
    "component_crx_cache",
    "extensions_crx_cache",
    "GrShaderCache",
    "ShaderCache",
    "GPUPersistentCache",
    "Default/Cache",
    "Default/Code Cache",
    "Default/GPUCache",
    "Default/DawnGraphiteCache",
    "Default/DawnWebGPUCache",
)
ICON = Path(__file__).with_name("icone.ico")
SHORTCUT = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
    "(Join-Path ([Environment]::GetFolderPath('Desktop')) 'Clipper.lnk'));"
    "$s.TargetPath = $env:CLIPPER_EXE; $s.Arguments = '-m app.window';"
    "$s.WorkingDirectory = $env:CLIPPER_DIR; $s.IconLocation = $env:CLIPPER_ICON;"
    "$s.Description = 'Cortes verticais'; $s.Save(); $s.FullName"
)


def edge() -> Path:
    for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        path = Path(os.environ.get(name, "")) / "Microsoft/Edge/Application/msedge.exe"
        if path.is_file():
            return path
    raise ClipperError("no_edge", "Não achei o Microsoft Edge. Use o Abrir Clipper.cmd.")


def show(url: str, profile: Path) -> None:
    """Perfil separado: não mistura com o Edge do usuário, e dá para saber se a janela fechou."""
    subprocess.Popen(
        [str(edge()), f"--app={url}", f"--user-data-dir={profile}", "--window-size=1280,900",
         "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
         f"--disk-cache-size={CACHE_BYTES}"],
    )  # fmt: skip


def is_open(profile: Path) -> bool:
    """O Edge mantém este arquivo preso enquanto houver uma janela do perfil."""
    try:
        (profile / "lockfile").unlink()
    except FileNotFoundError:
        return False
    except PermissionError:
        return True
    return False


def clear_cache(profile: Path) -> None:
    if is_open(profile):
        return
    for name in CACHES:
        shutil.rmtree(profile / name, ignore_errors=True)


def wait_close(profile: Path, seconds_to_open: float = 30) -> None:
    limit = time.monotonic() + seconds_to_open
    while not is_open(profile) and time.monotonic() < limit:
        time.sleep(0.5)
    while is_open(profile):
        time.sleep(1)


def create_shortcut() -> str:
    env = os.environ | {
        "CLIPPER_EXE": str(Path(sys.executable).with_name("pythonw.exe")),
        "CLIPPER_DIR": str(ROOT / "backend"),
        "CLIPPER_ICON": str(ICON),
    }
    run = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", SHORTCUT],
        env=env, capture_output=True, check=False,
    )  # fmt: skip
    if run.returncode:
        raise ClipperError("shortcut_failed", "Não consegui criar o atalho na Área de Trabalho.")
    return run.stdout.decode(errors="replace").strip()


def main() -> int:
    """Chamado pelo atalho. Liga o Clipper com o terminal escondido e mostra o erro, se houver."""
    folder = load_settings().data_dir / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"janela-{os.getpid()}.log"
    with log.open("wb") as out:
        code = subprocess.run(
            [str(Path(sys.executable).with_name("python.exe")), "-m", "app.cli", "janela"],
            stdin=subprocess.DEVNULL, stdout=out, stderr=out, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        ).returncode  # fmt: skip
    lines = log.read_text("utf-8", "replace").strip().splitlines()
    if code == 0:
        log.unlink()
    elif sys.platform == "win32":
        import ctypes

        text = (lines or ["O Clipper parou sem dizer o motivo."])[-1]
        ctypes.windll.user32.MessageBoxW(None, f"{text}\n\nDetalhes: {log}", "Clipper", 0x10)
    return code


if __name__ == "__main__":
    sys.exit(main())
