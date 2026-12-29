"""Segredos: o `.env` guarda a credencial do Google; o Windows criptografa os tokens."""

import ctypes
import json
import re
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

from app.core.errors import ClipperError
from app.core.files import atomic_path

ID, SECRET = "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"  # noqa: S105


@dataclass(frozen=True)
class Credentials:
    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


def credentials(env_path: Path | None) -> Credentials | None:
    """Lido a cada uso. Não vai para `os.environ`: o Claude e o FFmpeg herdariam."""
    values = dict(_pairs(env_path)) if env_path else {}
    if not values.get(ID) or not values.get(SECRET):
        return None
    return Credentials(values[ID], values[SECRET])


def _pairs(path: Path) -> list[tuple[str, str]]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return []
    found = [line.split("=", 1) for line in lines if "=" in line and not line.startswith("#")]
    return [(key.strip(), value.strip().strip("\"'")) for key, value in found]


def import_credentials(env_path: Path, downloaded: Path) -> None:
    """Copia a credencial do arquivo baixado do Google para o `.env`, sem mostrar nada."""
    wrong = ClipperError(
        "bad_credentials",
        "Este não é o arquivo de credencial do Google. Baixe o JSON de um cliente do tipo "
        "App para computador.",
        422,
    )
    try:
        if downloaded.stat().st_size > 20_000:
            raise wrong
        data = json.loads(downloaded.read_text(encoding="utf-8"))["installed"]
        pair = (data["client_id"], data["client_secret"])
    except (OSError, ValueError, KeyError, TypeError):
        raise wrong from None  # Sem a causa: ela poderia levar o segredo para o log.
    if not all(isinstance(v, str) and re.fullmatch(r"[\w.\-]{8,300}", v) for v in pair):
        raise wrong
    old = env_path.read_text(encoding="utf-8-sig") if env_path.is_file() else ""
    keep = [x for x in old.splitlines() if x.split("=", 1)[0].strip() not in (ID, SECRET)]
    with atomic_path(env_path) as tmp:
        text = "\n".join([*keep, f"{ID}={pair[0]}", f"{SECRET}={pair[1]}"]) + "\n"
        tmp.write_text(text, encoding="utf-8")


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def protect(text: str) -> bytes:
    """Criptografa com a conta do Windows: só este usuário, neste computador, abre."""
    return _crypt("CryptProtectData", text.encode())


def unprotect(blob: bytes) -> str | None:
    """None se não abre: outro usuário, outro computador ou dado estragado."""
    try:
        return _crypt("CryptUnprotectData", blob).decode()
    except (OSError, ValueError):
        return None


def _crypt(name: str, data: bytes) -> bytes:
    source = _Blob(len(data), ctypes.create_string_buffer(data, len(data)))
    out = _Blob()
    no_window = 1
    if not getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)(
        ctypes.byref(source), None, None, None, None, no_window, ctypes.byref(out)
    ):
        raise OSError(ctypes.get_last_error(), "falha na proteção de dados do Windows")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(out.data)
