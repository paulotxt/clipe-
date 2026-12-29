"""Download de link direto. Toda conexão, até após redirecionar, vai para um IP já conferido."""

import http.client
import ipaddress
import re
import shutil
import socket
import ssl
import time
from pathlib import Path
from urllib.parse import SplitResult, parse_qs, quote, unquote, urlencode, urljoin, urlsplit

from app.core.errors import ClipperError
from app.core.files import atomic_path
from app.core.media import ProgressSink

MAX_REDIRECTS = 5
SOCKET_TIMEOUT = 30
CHUNK = 1024 * 1024
MIN_FREE = 5 * 1024**3
YOUTUBE = ("youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com")
DRIVE, DROPBOX = "Google Drive", "Dropbox"
SHARED = {"drive.google.com": DRIVE, "dropbox.com": DROPBOX, "www.dropbox.com": DROPBOX}
BLOCKED_NETS = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "2002::/16", "2001::/32")]


def _is_public(ip_text: str) -> bool:
    ip = ipaddress.ip_address(ip_text)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    # Os blocos extras embutem um IPv4 no endereço e poderiam levar à rede interna.
    return ip.is_global and not ip.is_multicast and not any(ip in net for net in BLOCKED_NETS)


def _resolve(host: str, port: int) -> str:
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise ClipperError(
            "host_not_found", "Não encontrei esse site. Confira o link e a internet.", 422
        ) from exc
    ips = [str(item[4][0]) for item in found]
    if not ips or not all(_is_public(ip) for ip in ips):
        raise ClipperError(
            "blocked_address",
            "Este link aponta para um endereço interno, e por segurança ele não é aceito.",
            422,
        )
    return ips[0]


def _check(url: str) -> tuple[SplitResult, str]:
    """Devolve o link separado e o nome do site na forma exata usada para conectar."""
    try:
        parts = urlsplit(url)
        # O IDNA converte letras e pontos equivalentes, como "ｙｏｕｔｕｂｅ。com".
        host = (parts.hostname or "").encode("idna").decode().rstrip(".").lower()
        _ = parts.port
    except ValueError as exc:
        raise ClipperError("invalid_url", "Este link não é válido. Copie de novo.", 422) from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise ClipperError("invalid_scheme", "Só aceito links que começam com http ou https.", 422)
    if any(host == d or host.endswith("." + d) for d in YOUTUBE):
        raise ClipperError(
            "youtube_link",
            "O Clipper não baixa vídeos do YouTube, porque os Termos do YouTube não permitem. "
            "Use o arquivo original do vídeo. Se o canal é seu, você também pode baixá-lo no "
            "YouTube Studio: Conteúdo > menu de três pontos do vídeo > Fazer download "
            "(a cópia vem em até 720p). Se o vídeo é de outra pessoa, peça o arquivo e a "
            "autorização a ela.",
            422,
        )
    if not host or parts.username or parts.password:
        raise ClipperError("invalid_url", "Use um link sem usuário e senha.", 422)
    if any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ClipperError("invalid_url", "Este link tem espaços ou caracteres inválidos.", 422)
    return parts, host


def _shared(url: str) -> tuple[str, str]:
    """Troca o link de compartilhar, que abre uma página, pelo do arquivo. Devolve também o site."""
    parts, host = _check(url)
    site = SHARED.get(host, "")
    if not site:
        return url, ""
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    if "/folders/" in parts.path or re.match(r"/(scl/fo|sh)/", parts.path):
        raise ClipperError(
            "shared_folder", "Este link é de uma pasta. Copie o link do arquivo de vídeo.", 422
        )
    if site == DROPBOX:
        query.pop("raw", None)
        return parts._replace(query=urlencode({**query, "dl": "1"})).geturl(), site
    found = re.search(r"/file/(?:u/\d+/)?d/([\w-]+)", parts.path)
    file_id = found[1] if found else query.get("id", "")
    if not re.fullmatch(r"[\w-]+", file_id):
        raise ClipperError(
            "invalid_url", "Não achei o arquivo neste link do Google Drive. Copie de novo.", 422
        )
    # `confirm` pula a página que avisa que o arquivo é grande demais para o antivírus deles.
    ask = {"id": file_id, "export": "download", "confirm": "t"}
    if "resourcekey" in query:
        ask["resourcekey"] = query["resourcekey"]
    return f"https://drive.usercontent.google.com/download?{urlencode(ask)}", site


def _not_shared(site: str) -> ClipperError:
    return ClipperError(
        "not_shared",
        f"O {site} não entregou o arquivo. Confira se ele está compartilhado com “qualquer pessoa "
        "com o link” e se o download é permitido. Se estiver, o limite de downloads do dia pode "
        "ter acabado: baixe pelo navegador e informe o arquivo.",
    )


class _PinnedConnection(http.client.HTTPConnection):
    """Conecta ao IP conferido, mas usa o nome do site no cabeçalho e no certificado."""

    def __init__(self, parts: SplitResult, host: str) -> None:
        self._tls = parts.scheme.lower() == "https"
        port = parts.port or (443 if self._tls else 80)
        self.default_port = 443 if self._tls else 80
        super().__init__(host, port, timeout=SOCKET_TIMEOUT)

    def connect(self) -> None:
        sock = socket.create_connection((_resolve(self.host, self.port), self.port), SOCKET_TIMEOUT)
        if self._tls:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
        self.sock = sock


class DirectUrlSource:
    kind = "url"

    def accepts(self, ref: str) -> bool:
        return "://" in ref

    def validate(self, ref: str) -> str:
        url = ref.strip().strip('"').strip()
        _shared(url)
        return url

    def display_name(self, ref: str) -> str:
        parts = urlsplit(ref)
        if parts.hostname == "drive.google.com":  # O link não traz o nome do arquivo.
            return "Vídeo do Google Drive"
        return Path(unquote(parts.path)).stem or parts.hostname or "vídeo"

    def acquire(self, ref: str, folder: Path, ctx: ProgressSink) -> Path:
        final = folder / "original.video"
        if final.is_file():  # Só existe com este nome depois de baixado por inteiro.
            return final
        try:
            return self._download(ref, folder, ctx)
        except (OSError, http.client.HTTPException) as exc:
            raise ClipperError(
                "download_failed",
                "O download falhou no meio. Confira a internet e use “retomar”.",
            ) from exc

    def __init__(self, max_bytes: int, max_seconds: int) -> None:
        self.max_bytes = max_bytes
        self.max_seconds = max_seconds

    def _download(self, url: str, folder: Path, ctx: ProgressSink) -> Path:
        deadline = time.monotonic() + self.max_seconds
        url, site = _shared(url)
        for _ in range(MAX_REDIRECTS + 1):
            parts, host = _check(url)
            conn = _PinnedConnection(parts, host)
            try:
                target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                target = quote(target, safe="%/?:@!$&'()*+,;=~-._[]")  # Acentos no caminho.
                conn.request("GET", target, headers={"User-Agent": "Clipper/0.1", "Accept": "*/*"})
                res = conn.getresponse()
                location = res.getheader("Location")
                if res.status in (301, 302, 303, 307, 308) and location:
                    url = urljoin(url, location)
                    continue
                page = (res.getheader("Content-Type") or "").lower().startswith("text/html")
                if site and (page or res.status != 200):
                    raise _not_shared(site)
                if res.status != 200:
                    raise ClipperError(
                        "download_refused",
                        f"O site recusou o download (código {res.status}). "
                        "Confira se o link ainda vale e se abre sem login.",
                    )
                if page:
                    raise ClipperError(
                        "not_a_file",
                        "Este link abre uma página, não um arquivo de vídeo. "
                        "Baixe o vídeo e informe o arquivo.",
                    )
                return self._save(res, folder, ctx, deadline)
            finally:
                conn.close()
        raise ClipperError("too_many_redirects", "Este link redireciona vezes demais.")

    def _save(
        self, res: http.client.HTTPResponse, folder: Path, ctx: ProgressSink, deadline: float
    ) -> Path:
        too_big = ClipperError(
            "too_big", f"O vídeo passa do limite de {self.max_bytes // 1024**3} GB por link."
        )
        no_space = ClipperError("disk_full", "Falta espaço em disco. Libere espaço e retome.")
        header = res.getheader("Content-Length") or ""
        total = int(header) if header.isdigit() else 0
        folder.mkdir(parents=True, exist_ok=True)
        if total > self.max_bytes:
            raise too_big
        if shutil.disk_usage(folder).free < total + MIN_FREE:
            raise no_space
        # O nome não vem do site. O tipo é conferido depois, pelo ffprobe.
        final = folder / "original.video"
        done = 0
        with atomic_path(final) as tmp:
            with tmp.open("wb") as out:
                while chunk := res.read1(CHUNK):
                    done += len(chunk)
                    if done > self.max_bytes:
                        raise too_big
                    if time.monotonic() > deadline:
                        raise ClipperError("download_timeout", "O download demorou demais.")
                    if not total and shutil.disk_usage(folder).free < MIN_FREE:
                        raise no_space
                    out.write(chunk)
                    ctx.progress(done / total if total else 0, f"Baixando: {done // 1024**2} MB")
            if total and done != total:
                raise http.client.IncompleteRead(b"", total - done)
        return final
