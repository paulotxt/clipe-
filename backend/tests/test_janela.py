import asyncio
import socket
import threading
import time
import urllib.request
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from app import cli, window
from app.api import main
from app.core.errors import ClipperError
from app.db import database


def test_sabe_se_a_janela_esta_aberta(tmp_path):
    assert not window.is_open(tmp_path)
    with (tmp_path / "lockfile").open("w"):  # Preso, como o Edge deixa.
        assert window.is_open(tmp_path)
    assert not window.is_open(tmp_path)  # Sobra de um Edge que caiu: não segura o Clipper ligado.


def test_limpa_so_o_cache_e_so_com_a_janela_fechada(tmp_path):
    keep = ["Default/Preferences", "Default/Local Storage/a", "Default/Network/Cookies",
            "Default/Service Worker/CacheStorage/a", "Local State"]  # fmt: skip
    junk = [f"{name}/x" for name in window.CACHES]
    for name in keep + junk:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    with (tmp_path / "lockfile").open("w"):
        window.clear_cache(tmp_path)
        assert all((tmp_path / name).exists() for name in keep + junk)
    window.clear_cache(tmp_path)
    assert all((tmp_path / name).exists() for name in keep)
    assert not any((tmp_path / name).exists() for name in junk)
    window.clear_cache(tmp_path / "nunca aberta")


def test_o_edge_abre_com_limite_de_cache(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(window, "edge", lambda: "edge")
    monkeypatch.setattr(window.subprocess, "Popen", seen.append)
    window.show("http://127.0.0.1", tmp_path)
    assert f"--disk-cache-size={50 * 1024**2}" in seen[0]


def test_fechar_a_janela_termina_os_cortes_e_desliga(settings, monkeypatch):
    class Worker:
        ended = False

        def terminate(self):
            self.ended = True

        def wait(self): ...

    with socket.socket() as free:  # A porta normal pode ser do Clipper do usuário, ligado agora.
        free.bind(("127.0.0.1", 0))
        settings = replace(settings, port=free.getsockname()[1])
    worker, seen, cleared, closed = Worker(), [], [], threading.Event()
    monkeypatch.setattr(cli, "SCREENS", settings.data_dir)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(cli, "_start_worker", lambda: worker)
    monkeypatch.setattr(window, "edge", lambda: None)
    monkeypatch.setattr(window, "show", lambda url, _profile: seen.append(url))
    monkeypatch.setattr(window, "clear_cache", lambda _profile: cleared.append(len(seen)))
    monkeypatch.setattr(window, "wait_close", lambda _profile: closed.wait(20))
    cli.migrate(settings.db_path)
    run = threading.Thread(target=cli._open, args=(settings, True))
    run.start()
    limit = time.monotonic() + 20
    while not seen and time.monotonic() < limit:
        time.sleep(0.05)
    assert urllib.request.urlopen(f"{seen[0]}/api/health", timeout=5).status == 200
    assert cli._open(settings, True) == 0 and len(seen) == 2  # Segundo clique: só outra janela.
    assert cleared == [0]  # Uma vez, antes de a janela abrir.
    assert not worker.ended
    with database.connect(settings.db_path) as db:
        db.execute("INSERT INTO worker_status VALUES (1, 1, ?)", (time.time(),))
        db.execute(
            "INSERT INTO projects VALUES ('p','n','file','r',NULL,'own','','t','d',NULL,"
            "NULL,NULL,NULL,NULL,'c',NULL)"
        )
        db.execute(
            "INSERT INTO jobs (id, project_id, status, created_at, kind) "
            "VALUES ('j', 'p', 'running', 'c', 'select')"
        )
    closed.set()
    time.sleep(5)
    assert run.is_alive() and not worker.ended  # Fechada, mas ainda há um corte em andamento.
    with database.connect(settings.db_path) as db:
        db.execute("UPDATE jobs SET status = 'done'")
    run.join(20)
    assert not run.is_alive() and worker.ended


def test_video_aberto_na_tela_nao_impede_de_desligar(settings, monkeypatch):
    """Sem limite, o servidor espera para sempre o vídeo que a janela fechada deixou pela metade."""
    app, ended, stop = FastAPI(), threading.Event(), threading.Event()

    @app.get("/video")
    async def video():
        async def endless():
            while True:
                yield b"x" * 1024
                await asyncio.sleep(0.1)

        return StreamingResponse(endless())

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        settings = replace(settings, port=free.getsockname()[1])
    worker = SimpleNamespace(terminate=ended.set, wait=lambda: None)
    monkeypatch.setattr(cli, "_start_worker", lambda: worker)
    monkeypatch.setattr(main, "create_app", lambda _settings: app)
    run = threading.Thread(target=cli._serve, args=(settings, stop.wait), daemon=True)
    run.start()
    time.sleep(2)
    with urllib.request.urlopen(f"http://127.0.0.1:{settings.port}/video", timeout=5) as open_video:
        assert open_video.read(10)
        stop.set()
        assert ended.wait(12)


def test_sem_worker_a_fila_nao_segura_o_clipper(settings):
    cli.migrate(settings.db_path)
    with database.connect(settings.db_path) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute(
            "INSERT INTO jobs (id, project_id, status, created_at, kind) "
            "VALUES ('j', 'p', 'queued', 'c', 'select')"
        )
        db.execute("INSERT INTO worker_status VALUES (1, 1, ?)", (time.time() - 90,))
        assert not cli._busy(settings)
        db.execute("UPDATE worker_status SET seen_at = ?", (time.time(),))
        assert cli._busy(settings)


def test_sem_edge_avisa(monkeypatch):
    for name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(name, "C:/nada")
    with pytest.raises(ClipperError, match="Abrir Clipper.cmd"):
        window.edge()
