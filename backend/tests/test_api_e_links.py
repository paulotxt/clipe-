import http.server
import threading

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.core.errors import ClipperError
from app.sources import direct_url
from app.sources.direct_url import DirectUrlSource, _is_public


class NoCancel:
    def progress(self, fraction, message): ...
    def check_cancel(self): ...
    def milestone(self): ...


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        yield client


def body(source, **kw):
    return {"source": str(source), "rights": {"basis": "own"}} | kw


def test_cria_cancela_e_retoma(api, video):
    response = api.post("/api/projects", json=body(f'"{video}"'))
    assert response.status_code == 201
    project = response.json()
    assert project["name"] == "Entrevista São João"
    assert project["rights"]["declared_at"]
    job = project["job"]["id"]
    assert api.get(f"/api/projects/{project['id']}/transcript").status_code == 404
    assert api.post(f"/api/jobs/{job}/cancel").json()["status"] == "cancelled"
    assert api.post(f"/api/jobs/{job}/retry").json()["status"] == "queued"
    assert api.get("/api/health").json() == {"ok": True, "worker_on": False}


def test_direitos_sao_obrigatorios(api, video):
    missing = api.post("/api/projects", json={"source": str(video)})
    assert missing.status_code == 422 and "direitos" in missing.json()["error"]["message"]
    no_note = api.post("/api/projects", json=body(video, rights={"basis": "authorized"}))
    assert no_note.json()["error"]["code"] == "rights_note_required"
    assert api.get("/api/projects").json() == []


@pytest.mark.parametrize(
    "link",
    [
        "https://www.youtube.com/watch?v=abc",
        "https://youtu.be/abc",
        "http://m.youtube.com/shorts/abc",
        "HTTPS://YouTube.com./watch?v=abc",
        "https://music.youtube.com/watch?v=abc",
        "youtube.com/watch?v=abc",
        "www.youtube.com/watch?v=abc",
        "youtu.be/abc",
        "https://ｙｏｕｔｕｂｅ.com/watch?v=abc",
        "https://youtube。com/watch?v=abc",
        "https://you\u00adtube.com/watch?v=abc",
    ],
)
def test_youtube_recebe_orientacao(api, link):
    error = api.post("/api/projects", json=body(link)).json()["error"]
    assert error["code"] == "youtube_link"
    assert "arquivo original" in error["message"] and "YouTube Studio" in error["message"]


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("ftp://site.com/a.mp4", "invalid_scheme"),
        ("file:///C:/a.mp4", "invalid_scheme"),
        ("https://eu:senha@site.com/a.mp4", "invalid_url"),
        ("video.mp4", "invalid_path"),
        (r"\\servidor\pasta\a.mp4", "network_path"),
        (r"\/127.0.0.1\C$\a.mp4", "network_path"),
        (r"/\127.0.0.1\C$\a.mp4", "network_path"),
        (r"\\?\C:\a.mp4", "network_path"),
        ("https://" + "a" * 70 + ".com/a.mp4", "invalid_url"),
        (r"C:\não existe\a.mp4", "file_not_found"),
        ("C:\\", "is_folder"),
    ],
)
def test_entradas_recusadas(api, source, code):
    assert api.post("/api/projects", json=body(source)).json()["error"]["code"] == code


def test_site_externo_nao_alcanca_a_api(api):
    assert api.get("/api/projects", headers={"Host": "malicioso.com"}).status_code == 400


def test_respostas_levam_as_protecoes_do_navegador(api):
    foreign = api.post("/api/pick-file", headers={"Origin": "http://malicioso.com"})
    assert foreign.status_code == 403
    for answer in (api.get("/api/health"), api.get("/"), foreign):
        assert answer.headers["X-Content-Type-Options"] == "nosniff"
        assert answer.headers["Referrer-Policy"] == "no-referrer"
        policy = answer.headers["Content-Security-Policy"]
        assert "default-src 'self'" in policy and "frame-ancestors 'none'" in policy
        assert "unsafe" not in policy


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_documentacao_da_api_desligada(api, path):
    assert api.get(path).status_code == 404


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "10.0.0.1", "192.168.0.1", "169.254.169.254", "0.0.0.0", "100.64.0.1", "::1",
     "::ffff:127.0.0.1", "fe80::1", "fd00::1", "64:ff9b::7f00:1", "2002:7f00:1::", "224.0.0.1"],
)  # fmt: skip
def test_enderecos_internos_bloqueados(ip):
    assert not _is_public(ip)


def test_enderecos_publicos_aceitos():
    assert _is_public("8.8.8.8") and _is_public("2606:4700:4700::1111")


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {"/interno": "http://10.0.0.1/x", "/yt": "https://youtu.be/x", "/ok": "/v.mp4",
                  "/laco": "/laco", "/arq": "file:///c:/x"}  # fmt: skip
        if self.path in routes:
            self.send_response(302)
            self.send_header("Location", routes[self.path])
            self.end_headers()
            return
        self.send_response(200)
        page = self.path == "/pagina"
        self.send_header("Content-Type", "text/html" if page else "video/mp4")
        sizes = {"/v.mp4": 1000, "/cortado": 5000, "/mentira": None, "/grande": 10**12}
        size = sizes.get(self.path, 1000)
        if size:
            self.send_header("Content-Length", str(size))
        self.end_headers()
        data = b"x" * (3 * 1024**2 if size is None else 1000)
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def log_message(self, *args): ...


@pytest.fixture
def site(monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    real = direct_url._resolve
    # Só o nome "teste.exemplo" vai para o servidor local; o resto passa pela regra real.
    monkeypatch.setattr(
        direct_url,
        "_resolve",
        lambda host, port: "127.0.0.1" if host == "teste.exemplo" else real(host, port),
    )
    yield f"http://teste.exemplo:{server.server_port}"
    server.shutdown()


def test_download_segue_redirecionamento(site, tmp_path):
    path = DirectUrlSource(10**6, 30).acquire(f"{site}/ok", tmp_path, NoCancel())
    assert path.stat().st_size == 1000
    assert [p.name for p in tmp_path.iterdir()] == ["original.video"]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/interno", "blocked_address"),
        ("/yt", "youtube_link"),
        ("/arq", "invalid_scheme"),
        ("/laco", "too_many_redirects"),
        ("/pagina", "not_a_file"),
        ("/grande", "too_big"),
        ("/mentira", "too_big"),
        ("/cortado", "download_failed"),
    ],
)
def test_downloads_recusados(site, tmp_path, path, code):
    with pytest.raises(ClipperError) as error:
        DirectUrlSource(10**6, 30).acquire(site + path, tmp_path, NoCancel())
    assert error.value.code == code
    assert list(tmp_path.iterdir()) == []


def test_link_com_acento_no_caminho(site, tmp_path):
    path = DirectUrlSource(10**6, 30).acquire(f"{site}/vídeo.mp4?t=ação", tmp_path, NoCancel())
    assert path.stat().st_size == 1000


DRIVE = "https://drive.usercontent.google.com/download?id=1aB_-9&export=download&confirm=t"


@pytest.mark.parametrize(
    ("link", "asked"),
    [
        ("https://drive.google.com/file/d/1aB_-9/view?usp=sharing", DRIVE),
        ("https://drive.google.com/file/u/0/d/1aB_-9/edit", DRIVE),
        ("https://drive.google.com/open?id=1aB_-9", DRIVE),
        (
            "https://drive.google.com/file/d/1aB_-9/view?resourcekey=0-x",
            DRIVE + "&resourcekey=0-x",
        ),
        (
            "https://www.dropbox.com/scl/fi/abc/v.mp4?rlkey=k&dl=0",
            "https://www.dropbox.com/scl/fi/abc/v.mp4?rlkey=k&dl=1",
        ),
        ("https://outro.com/v.mp4?dl=0", "https://outro.com/v.mp4?dl=0"),
        ("https://drive.google.com.outro.com/file/d/1/view",) * 2,
    ],
)
def test_link_de_compartilhar_vira_o_do_arquivo(link, asked):
    assert direct_url._shared(link)[0] == asked


def test_cria_projeto_com_link_do_drive(api):
    project = api.post("/api/projects", json=body("drive.google.com/file/d/1aB_-9/view")).json()
    assert project["name"] == "Vídeo do Google Drive"


@pytest.mark.parametrize(
    ("link", "code"),
    [
        ("https://drive.google.com/drive/folders/1aB", "shared_folder"),
        ("https://www.dropbox.com/scl/fo/abc/x?dl=0", "shared_folder"),
        ("https://drive.google.com/drive/my-drive", "invalid_url"),
    ],
)
def test_link_de_pasta_ou_sem_arquivo(api, link, code):
    assert api.post("/api/projects", json=body(link)).json()["error"]["code"] == code


@pytest.mark.parametrize(("path", "code"), [("/ok", ""), ("/pagina", "not_shared")])
def test_baixa_do_drive_ou_explica_o_compartilhamento(site, tmp_path, monkeypatch, path, code):
    monkeypatch.setattr(direct_url, "_shared", lambda _url: (site + path, "Google Drive"))
    source = DirectUrlSource(10**6, 30)
    if not code:
        assert source.acquire("x", tmp_path, NoCancel()).stat().st_size == 1000
        return
    with pytest.raises(ClipperError) as error:
        source.acquire("x", tmp_path, NoCancel())
    assert error.value.code == code and "qualquer pessoa" in error.value.message
    assert list(tmp_path.iterdir()) == []
