"""Publicação no YouTube, sempre contra um Google de mentira."""

import json
import re
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_google import CLIENT, FakeGoogle
from fastapi.testclient import TestClient
from test_revisao import approve, base, work  # noqa: F401

from app.api import publish as routes
from app.api.main import create_app
from app.core.config import load_settings
from app.core.secrets import credentials, import_credentials, protect, unprotect
from app.db.database import connect
from app.publishing import google, sender

HOST = "http://127.0.0.1"


@pytest.fixture(scope="module")
def exported(base, tmp_path_factory):  # noqa: F811
    config, _, copy = base
    shutil.rmtree(config.data_dir)
    shutil.copytree(copy, config.data_dir)
    with TestClient(create_app(config), base_url=HOST) as client:
        project = client.get("/api/projects").json()[0]["id"]
        clip = client.get(f"/api/projects/{project}/clips").json()[0]
        assert approve(client, clip).json()["status"] == "approved"
        assert client.post(f"/api/clips/{clip['id']}/export").status_code == 202
        work(config)
    done = tmp_path_factory.mktemp("com-final") / "dados"
    shutil.copytree(config.data_dir, done)
    return config, done, clip["id"]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(google, "PART", 256 * 1024)
    server = FakeGoogle()
    yield server
    server.server.shutdown()


@pytest.fixture
def settings(exported, fake, tmp_path):
    config, done, _ = exported
    shutil.rmtree(config.data_dir)
    shutil.copytree(done, config.data_dir)
    return replace(config, env_path=tmp_path / ".env", google=fake.urls)


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings), base_url=HOST) as client:
        yield client


@pytest.fixture
def linked(api, settings, tmp_path, fake):
    """Já configurado e conectado, pelo mesmo caminho da tela."""
    file = tmp_path / "client_secret.json"
    file.write_text(json.dumps(CLIENT), encoding="utf-8")
    import_credentials(settings.env_path, file)
    login(api)
    assert api.get("/api/accounts").json()["youtube"]["state"] == "connected"
    return api


def login(api):
    import httpx

    url = api.post("/api/accounts/youtube/connect").json()["url"]
    back = httpx.get(url, follow_redirects=False).headers["location"]
    answer = api.get(back.replace("http://127.0.0.1:8000", ""), follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == "/#/contas"
    return back


@pytest.fixture
def clip_id(exported):
    return exported[2]


def order(api, clip_id, **changes):
    shown = api.get(f"/api/clips/{clip_id}/publish").json()
    return {
        "request_id": "pedido-0000000001",
        **{k: shown[k] for k in ("version_id", "final_sha256", "texts_sha256")},
        "channel_id": (shown["channel"] or {"channel_id": "x"})["channel_id"],
        "privacy": "private", "publish_at": None, "made_for_kids": False, "synthetic": False,
        "paid_promotion": False,
    } | changes  # fmt: skip


def publish(api, clip_id, **changes):
    return api.post(f"/api/clips/{clip_id}/publish", json=order(api, clip_id, **changes))


def send(settings, times=1):
    waits = []
    for _ in range(times):
        assert sender.run_once(settings, waits.append)
    return waits


def last(api):
    return api.get("/api/publications").json()[0]


def test_envio_completo(linked, settings, fake, clip_id):
    shown = linked.get(f"/api/clips/{clip_id}/publish").json()
    assert (
        shown["problem"] == ""
        and not shown["already_sent"]
        and shown["channel"]["title"] == "Canal de teste"
    )
    made = publish(linked, clip_id, synthetic=True)
    assert made.status_code == 202 and made.json()["status"] == "pending"
    assert fake.sessions == {}  # Quem envia é o worker.
    send(settings)
    video = fake.videos["video-1"]
    assert video["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                               "containsSyntheticMedia": True}  # fmt: skip
    assert video["paidProductPlacementDetails"] == {"hasPaidProductPlacement": False}
    assert video["snippet"] == {"title": shown["title"], "description": shown["description"]}
    assert fake.seen.count("part") > 2
    with connect(settings.db_path) as db:
        path = db.execute("SELECT final_path FROM publications").fetchone()[0]
        assert video["data"] == open(path, "rb").read()
        assert last(linked)["status"] == "processing"
        db.execute("UPDATE publications SET next_check_at = '2020'")
    send(settings)
    done = last(linked)
    assert (done["status"], done["remote_privacy"]) == ("sent", "private")
    assert done["url"] == "https://youtu.be/video-1"
    usage = linked.get("/api/accounts").json()["youtube"]["usage"]
    assert usage["uploads"] == 1 and usage["units"] == 2
    # O mesmo vídeo não vai de novo, nem com outro pedido.
    assert linked.get(f"/api/clips/{clip_id}/publish").json()["already_sent"]
    again = publish(linked, clip_id, request_id="pedido-0000000002")
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_sent"
    assert not sender.run_once(settings)


def test_sem_aprovacao_nao_publica(linked, settings, fake, clip_id):
    good = order(linked, clip_id)
    linked.post(f"/api/clips/{clip_id}/reopen")
    answer = linked.post(f"/api/clips/{clip_id}/publish", json=good)
    assert answer.status_code == 409 and answer.json()["error"]["code"] == "not_approved"
    assert not sender.run_once(settings) and "up" not in fake.seen


def test_banco_recusa_sem_aprovacao(linked, settings, clip_id):
    publish(linked, clip_id)
    with connect(settings.db_path) as db:
        for change in ("privacy = 'public'", "title = 'x'", "final_sha256 = 'x'"):
            with pytest.raises(sqlite3.IntegrityError, match="publication_is_fixed"):
                db.execute(f"UPDATE publications SET {change}")
        names = [r[1] for r in db.execute("PRAGMA table_info(publications)")]
        row = dict(db.execute("SELECT * FROM publications").fetchone())
        db.execute("UPDATE publications SET status = 'failed'")
        for status in ("pending", "sending"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE publications SET status = ?", (status,))
        insert = f"INSERT INTO publications VALUES ({','.join('?' * len(names))})"
        new = row | {"id": "n", "request_id": "n"}
        for bad in ({"final_sha256": "x"}, {"texts_sha256": "x"}, {"status": "sending"}):
            with pytest.raises(sqlite3.IntegrityError, match="not_approved"):
                db.execute(insert, [(new | bad)[n] for n in names])
        db.execute("UPDATE approvals SET revoked_at = 'agora'")
        with pytest.raises(sqlite3.IntegrityError, match="not_approved"):
            db.execute(insert, [new[n] for n in names])


def test_clique_duplo(linked, settings, fake, clip_id):
    body = order(linked, clip_id)
    bodies = [body, body, body | {"request_id": "pedido-0000000002"},
              body | {"request_id": "pedido-0000000003"}] * 3  # fmt: skip
    with ThreadPoolExecutor(12) as pool:
        got = list(pool.map(lambda b: linked.post(f"/api/clips/{clip_id}/publish", json=b), bodies))
    assert {a.status_code for a in got} == {202} and len({a.json()["id"] for a in got}) == 1
    send(settings)
    assert not sender.run_once(settings)
    assert len(fake.sessions) == len(fake.videos) == 1


def test_editar_derruba_o_que_esta_na_fila(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    linked.patch(f"/api/clips/{clip_id}", json={"tiktok": {"caption": "x", "hashtags": ""}})
    assert last(linked)["status"] == "cancelled" and "aprovação caiu" in last(linked)["message"]
    assert not sender.run_once(settings) and fake.sessions == {}


@pytest.mark.parametrize("how", ["edit", "cancel", "channel"])
def test_mudanca_no_meio_do_envio(linked, settings, fake, clip_id, how):
    made = publish(linked, clip_id).json()

    def act():
        if how == "cancel":
            linked.post(f"/api/publications/{made['id']}/cancel")
        elif how == "edit":
            linked.post(f"/api/clips/{clip_id}/reopen")
        else:
            with connect(settings.db_path) as db:
                db.execute("UPDATE accounts SET channel_id = 'UC2'")

    fake.hooks["part"] = act
    send(settings)
    assert fake.videos == {} and fake.seen.count("part") == 1
    code = {"edit": "not_approved", "cancel": "cancelled", "channel": "channel_changed"}[how]
    assert last(linked)["error_code"] == code
    with connect(settings.db_path) as db:
        assert db.execute("SELECT session FROM publications").fetchone()[0] is None


def test_quedas_no_meio_continuam_de_onde_parou(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    fake.faults = [("up", 503), ("part", "drop"), ("ask", "drop"), ("part", "lost"),
                   ("part", 500), ("part", 401)]  # fmt: skip
    waits = send(settings)
    assert len(waits) == 6 and waits[0] == 2
    assert len(fake.videos) == 1 and fake.faults == [] and last(linked)["status"] == "processing"


def test_internet_ruim_mas_andando_nao_desiste(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    fake.faults = [("part", "piece")] * 12
    assert send(settings) == [2] * 12
    assert fake.faults == [] and last(linked)["status"] == "processing"
    with connect(settings.db_path) as db:
        path = Path(db.execute("SELECT final_path FROM publications").fetchone()[0])
    assert fake.videos["video-1"]["data"] == path.read_bytes()


def test_volta_do_google_vem_de_outro_site(api):
    answer = api.get("/?state=x&code=y", headers={"Sec-Fetch-Site": "cross-site"},
                     follow_redirects=False)  # fmt: skip
    assert answer.status_code == 303


def finish_line(fake):
    """Faz a falha valer só na última parte."""
    session = fake.sessions[max(fake.sessions)]
    return session["size"] - len(session["data"]) <= google.PART


@pytest.mark.parametrize("gone", [False, True])
def test_resposta_final_perdida(linked, settings, fake, clip_id, gone):
    publish(linked, clip_id)

    def lose():
        if finish_line(fake):
            fake.faults = [("part", "lost")] + ([("ask", 404)] if gone else [])

    fake.hooks["part"] = lose
    send(settings)
    assert len(fake.videos) == 1  # O vídeo chegou: em nenhum caso vai outro.
    if not gone:
        assert last(linked)["status"] == "processing"
        return
    assert last(linked)["status"] == "uncertain"
    assert publish(linked, clip_id, request_id="pedido-0000000002").status_code == 409
    assert not sender.run_once(settings) and len(fake.sessions) == 1
    linked.post(f"/api/publications/{last(linked)['id']}/check")
    send(settings, 2)  # Procura no canal, acha e confere.
    assert (last(linked)["status"], last(linked)["video_id"]) == ("sent", "video-1")


def test_incerto_so_o_usuario_libera(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    fake.hooks["part"] = lambda: (
        finish_line(fake) and fake.faults.extend([("part", "drop"), ("ask", 404)])
    )
    send(settings)
    assert last(linked)["status"] == "uncertain" and fake.videos == {}
    linked.post(f"/api/publications/{last(linked)['id']}/check")
    send(settings)
    assert last(linked)["status"] == "uncertain"
    fake.hooks, fake.faults = {}, []
    linked.post(f"/api/publications/{last(linked)['id']}/release")
    assert publish(linked, clip_id, request_id="pedido-0000000002").status_code == 202
    send(settings)
    assert len(fake.videos) == 1


def test_programa_fechado_no_meio(linked, settings, fake, clip_id):
    class Killed(BaseException):
        pass

    def kill(_):
        raise Killed

    publish(linked, clip_id)
    fake.faults = [("part", "lost")]
    with pytest.raises(Killed):
        sender.run_once(settings, kill)
    assert last(linked)["status"] == "sending" and last(linked)["progress"] == 0
    send(settings)
    assert len(fake.sessions) == len(fake.videos) == 1  # A mesma sessão continuou.


@pytest.mark.parametrize("gone", [False, True])
def test_arquivo_some_depois_de_o_video_chegar(linked, settings, fake, clip_id, gone):
    class Killed(BaseException):
        pass

    def kill(_):
        raise Killed

    publish(linked, clip_id)
    fake.hooks["part"] = lambda: finish_line(fake) and fake.faults.append(("part", "lost"))
    with pytest.raises(Killed):
        sender.run_once(settings, kill)
    with connect(settings.db_path) as db:
        path = Path(db.execute("SELECT final_path FROM publications").fetchone()[0])
    if gone:
        path.unlink()
    else:
        path.write_bytes(b"outro")
    linked.post(f"/api/publications/{last(linked)['id']}/cancel")  # Tarde demais.
    send(settings)
    assert (last(linked)["status"], last(linked)["video_id"]) == ("processing", "video-1")
    assert last(linked)["cancel_requested"]


def test_sessao_vencida_antes_do_fim_recomeca(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    fake.faults = [("part", 404)]
    send(settings)
    assert len(fake.sessions) == 2 and len(fake.videos) == 1


def test_sem_internet_desiste_sem_publicar(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    fake.faults = [("up", "drop")] * 20
    waits = send(settings)
    assert waits == [2, 4, 8, 16, 32, 60, 60, 60, 60]
    assert last(linked)["error_code"] == "offline"
    fake.faults = []
    assert publish(linked, clip_id, request_id="pedido-0000000002").status_code == 202


def test_token_vencido(linked, settings, fake, clip_id):
    fake.access = "acesso-2"  # O antigo parou de valer: renova sozinho.
    publish(linked, clip_id)
    send(settings)
    assert len(fake.videos) == 1
    fake.access, fake.valid = "acesso-3", set()
    with connect(settings.db_path) as db:
        db.execute("UPDATE publications SET next_check_at = '2020'")
    send(settings)
    assert linked.get("/api/accounts").json()["youtube"]["state"] == "reconnect"
    shown = linked.get(f"/api/clips/{clip_id}/publish").json()
    assert "Conecte" in shown["problem"]
    assert last(linked)["status"] == "processing"  # Não inventa resultado.
    fake.valid = {"refresh-1"}
    login(linked)
    assert linked.get("/api/accounts").json()["youtube"]["state"] == "connected"


def test_outro_canal_nao_diz_que_o_video_sumiu(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    send(settings)
    mine, fake.channel = fake.channel, {"id": "UC2", "title": "Outro", "handle": ""}
    login(linked)
    videos, fake.videos = fake.videos, {}  # O outro canal não enxerga o vídeo privado.
    with connect(settings.db_path) as db:
        db.execute("UPDATE publications SET next_check_at = '2020'")
    send(settings)
    assert last(linked)["status"] == "processing" and not sender.run_once(settings)
    answer = linked.post(f"/api/publications/{last(linked)['id']}/check")
    assert answer.json()["error"]["code"] == "other_channel"
    fake.channel, fake.videos = mine, videos
    login(linked)
    send(settings)  # Reconectou o canal certo: confere sozinho.
    assert last(linked)["status"] == "sent"


def test_acesso_retirado_com_envio_na_fila(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    fake.access, fake.valid = "outro", set()
    send(settings)
    assert (
        last(linked)["error_code"] == "reconnect" and "Conecte de novo" in last(linked)["message"]
    )


@pytest.mark.parametrize("reason", ["quotaExceeded", "uploadLimitExceeded"])
def test_cota(linked, settings, fake, clip_id, reason):
    publish(linked, clip_id)
    fake.faults = [("up", reason)]
    send(settings)
    assert last(linked)["status"] == "failed" and reason in last(linked)["error_code"]
    assert "Nada foi publicado" in last(linked)["message"]


def test_agendamento(linked, settings, fake, clip_id):
    soon = datetime.now(UTC)
    for body in (
        {"publish_at": "2020-01-01T10:00:00+00:00"},
        {"publish_at": (soon + timedelta(minutes=5)).isoformat()},
        {"publish_at": (soon + timedelta(days=1)).replace(tzinfo=None).isoformat()},
        {"publish_at": "amanhã"},
        {"publish_at": (soon + timedelta(days=1)).isoformat(), "privacy": "public"},
    ):
        assert publish(linked, clip_id, **body).json()["error"]["code"] == "bad_schedule", body
    when = soon + timedelta(days=1)
    local = when.astimezone().isoformat()
    assert publish(linked, clip_id, publish_at=local).status_code == 202
    send(settings)
    status = fake.videos["video-1"]["status"]
    assert status["publishAt"] == when.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert status["privacyStatus"] == "private"
    with connect(settings.db_path) as db:
        db.execute("UPDATE publications SET next_check_at = '2020'")
        send(settings)
        again = db.execute("SELECT next_check_at FROM publications").fetchone()[0]
    assert last(linked)["status"] == "sent"
    assert datetime.fromisoformat(again) > when  # Confere depois da hora marcada.


def test_hora_marcada_vence_durante_o_envio(linked, settings, fake, clip_id, monkeypatch):
    when = datetime.now(UTC) + timedelta(minutes=20)
    publish(linked, clip_id, publish_at=when.isoformat())

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return when

    fake.hooks["part"] = lambda: monkeypatch.setattr(sender, "datetime", Later)
    send(settings)
    assert last(linked)["error_code"] == "late" and fake.videos == {}


def test_declaracoes_obrigatorias_e_textos(linked, clip_id):
    for missing in ("made_for_kids", "synthetic", "paid_promotion", "privacy", "publish_at"):
        body = order(linked, clip_id)
        del body[missing]
        assert linked.post(f"/api/clips/{clip_id}/publish", json=body).status_code == 422, missing
    body = order(linked, clip_id, texts_sha256="outro")
    answer = linked.post(f"/api/clips/{clip_id}/publish", json=body)
    assert answer.json()["error"]["code"] == "clip_changed"
    post = {"title": "a <b>", "description": "", "hashtags": ""}
    clip = linked.patch(f"/api/clips/{clip_id}", json={"youtube": post}).json()
    assert not set("<>") & set(clip["texts"]["youtube"]["title"])  # O YouTube não aceita.
    assert "Aprove" in linked.get(f"/api/clips/{clip_id}/publish").json()["problem"]
    assert publish(linked, clip_id).status_code == 422


def test_arquivo_final_trocado(linked, settings, fake, clip_id):
    with connect(settings.db_path) as db:
        path = db.execute("SELECT final_path FROM clip_versions WHERE final_path NOT NULL")
        path = path.fetchone()[0]
    publish(linked, clip_id)
    with open(path, "ab") as file:
        file.write(b"x")
    send(settings)
    assert last(linked)["error_code"] == "final_changed" and fake.sessions == {}
    answer = publish(linked, clip_id, request_id="pedido-0000000002")
    assert answer.json()["error"]["code"] == "final_changed"


@pytest.mark.parametrize("state", ["rejected", "deleted", "gone"])
def test_youtube_recusa_ou_perde_o_video(linked, settings, fake, clip_id, state):
    publish(linked, clip_id)
    send(settings)
    fake.upload_status = state
    with connect(settings.db_path) as db:
        db.execute("UPDATE publications SET next_check_at = '2020'")
        if state == "gone":
            fake.videos.clear()
            send(settings)
            assert last(linked)["status"] == "processing"  # A lista pode atrasar.
            db.execute("UPDATE publications SET next_check_at = '2020', checks = 40")
    send(settings)
    assert last(linked)["status"] == ("failed" if state == "rejected" else "removed")


def test_login(api, settings, fake, tmp_path, monkeypatch):
    account = lambda: api.get("/api/accounts").json()["youtube"]  # noqa: E731
    assert account()["state"] == "not_configured"
    answer = api.post("/api/accounts/youtube/connect")
    assert answer.json()["error"]["code"] == "not_configured"
    file = tmp_path / "c.json"
    monkeypatch.setattr(routes, "pick", lambda _: str(file))
    for wrong in (
        "{}",
        "oi",
        json.dumps({"web": CLIENT["installed"]}),
        json.dumps({"installed": {"client_id": "a\nB=1", "client_secret": "x" * 9}}),
    ):
        file.write_text(wrong, encoding="utf-8")
        assert api.post("/api/accounts/youtube/credentials").status_code == 422
    settings.env_path.write_text("# meu\nOUTRA=1\nGOOGLE_CLIENT_ID=velho\n", encoding="utf-8")
    file.write_text(json.dumps(CLIENT), encoding="utf-8")
    assert api.post("/api/accounts/youtube/credentials").json() == {"saved": True}
    assert settings.env_path.read_text(encoding="utf-8").startswith("# meu\nOUTRA=1\nGOOGLE_CL")
    assert "velho" not in settings.env_path.read_text(encoding="utf-8")
    assert account()["state"] == "disconnected"
    # Volta forjada, recusada ou sem permissão: nada conecta.
    api.get("/?state=x&code=y")
    assert "venceu" in account()["error"] and account()["state"] == "disconnected"
    url = api.post("/api/accounts/youtube/connect").json()["url"]
    assert "code_challenge_method=S256" in url and "segredo" not in url
    state = re.search("state=([^&]+)", url)[1]
    api.get("/?state=x&code=y")  # Um estranho não gasta o login verdadeiro.
    api.get(f"/?state={state}&error=access_denied")
    assert "não autorizou" in account()["error"]
    fake.scope = fake.scope.split()[0]
    login(api)
    assert "duas permissões" in account()["error"] and account()["state"] == "disconnected"
    fake.scope = " ".join(google.SCOPES)
    channel, fake.channel = fake.channel, None
    login(api)
    assert "não tem canal" in account()["error"]
    fake.channel = channel
    back = login(api)
    assert account()["state"] == "connected" and account()["error"] == ""
    api.get(back.replace("http://127.0.0.1:8000", ""))
    assert (account()["state"], account()["error"]) == ("connected", "")


def test_segredos_nao_vazam(linked, settings, fake, clip_id, caplog):
    publish(linked, clip_id)
    fake.faults = [("part", "drop"), ("part", 500)]
    send(settings)
    raw = b"".join(p.read_bytes() for p in settings.data_dir.glob("clipper.db*"))
    screens = "".join(
        linked.get(f"/api/{x}").text for x in ("accounts", "publications", "settings")
    )
    for secret in ("refresh-1", "acesso-1", "segredo-de-teste", "/session/"):
        assert secret.encode() not in raw and secret not in screens and secret not in caplog.text
    assert "segredo-de-teste" not in repr(credentials(settings.env_path)) + repr(settings)
    assert unprotect(protect("ação")) == "ação" and unprotect(b"lixo") is None


def test_desconectar(linked, settings, fake, clip_id):
    publish(linked, clip_id)
    assert linked.post("/api/accounts/youtube/disconnect").json()["error"]["code"] == "sending"
    send(settings)
    assert linked.post("/api/accounts/youtube/disconnect").json() == {"revoked": True}
    assert fake.revoked == ["refresh-1"]
    account = linked.get("/api/accounts").json()["youtube"]
    assert account["state"] == "disconnected" and account["channel"] is None
    assert last(linked)["video_id"] == "video-1"  # O histórico fica.
    login(linked)
    fake.faults = [("revoke", "drop")]
    assert linked.post("/api/accounts/youtube/disconnect").json() == {"revoked": False}


def test_so_fala_com_o_google(fake):
    real = google.Google()
    assert google.is_session(real, "https://www.googleapis.com/upload/x")
    for url in ("http://www.googleapis.com/x", "https://exemplo.com/", "https://xgoogleapis.com/"):
        assert not google.is_session(real, url)
    with pytest.raises(ValueError):
        google.request("GET", "http://exemplo.com/")
    assert load_settings().google == real


def test_canal_guardado_e_renovado(linked, settings, fake):
    fake.channel["title"] = "Nome novo"
    with connect(settings.db_path) as db:
        db.execute("UPDATE accounts SET checked_at = '2020-01-01T00:00:00+00:00'")
    assert not sender.run_once(settings)
    assert linked.get("/api/accounts").json()["youtube"]["channel"]["title"] == "Nome novo"
