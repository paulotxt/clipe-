"""Revisão e aprovação: a trava vale na API, no código e direto no banco."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import ffmpeg
from fastapi.testclient import TestClient
from test_selecao import FakeAI, Speech, clip, verdict, written

from app.analysis import texts
from app.api.main import create_app
from app.core.config import Settings
from app.db import jobs, projects
from app.editing import captions
from app.worker import main as worker


def no_engine(name):
    pytest.fail("não transcreve de novo")


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    """Um projeto pronto para revisar, feito uma vez. Cada teste recebe uma cópia."""
    folder = tmp_path_factory.mktemp("revisao")
    config = Settings(folder / "dados é", 8000, "fake", 50 * 1024**2, 60)
    movie = folder / "longo.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=s=64x64:r=5:d=60", "-f", "lavfi", "-i",
           "anoisesrc=d=60:r=16000:a=0.1:seed=2", "-c:v", "libx264", "-c:a", "aac", str(movie),
    )  # fmt: skip
    # Projeto criado pela tela: transcreve, escolhe e gera a prévia sem outro pedido.
    order = {"source": str(movie), "rights": {"basis": "own"},
             "selection": {"model": "opus", "budget_usd": 2, "style": "limpo"}}  # fmt: skip
    with TestClient(create_app(config), base_url="http://127.0.0.1") as client:
        assert client.post("/api/projects", json=order).status_code == 201
        work(config, FakeAI({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]}))
    copy = folder / "copia"
    shutil.copytree(config.data_dir, copy)
    return config, movie, copy


@pytest.fixture
def settings(base):
    config, _, copy = base
    shutil.rmtree(config.data_dir)
    shutil.copytree(copy, config.data_dir)
    return config


@pytest.fixture
def api(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        yield client


def work(settings, ai=None):
    """Roda a fila até esvaziar. Sem `ai`, qualquer transcrição ou chamada de IA falha."""
    while worker.run_one(settings, (lambda n: Speech(n)) if ai else no_engine, ai or FakeAI()):
        pass


@pytest.fixture
def made(api):
    project = api.get("/api/projects").json()[0]
    found = api.get(f"/api/projects/{project['id']}/clips").json()
    assert len(found) == 1, project["job"]
    assert found[0]["status"] == "ready" and found[0]["style"] == "limpo"
    return found[0]


def seen(clip):
    return {"version_id": clip["version"]["id"],
            "preview_sha256": clip["version"]["preview_sha256"],
            "texts_sha256": clip["texts_sha256"]}  # fmt: skip


def approve(api, clip):
    return api.post(f"/api/clips/{clip['id']}/approve", json=seen(clip))


def now_is(api, clip):
    return api.get(f"/api/clips/{clip['id']}").json()


def plan_words(db, clip):
    row = db.execute(
        "SELECT plan_json FROM clip_versions WHERE clip_id = ? ORDER BY number DESC", (clip["id"],)
    ).fetchone()
    return [w[0] for w in json.loads(row["plan_json"])["captions"]["words"]]


def test_fluxo_inteiro_sem_transcrever_de_novo(api, settings, db, made):
    url = f"/api/clips/{made['id']}"
    detail = now_is(api, made)
    line = detail["captions"][1]
    assert 0 <= detail["captions"][0]["at"] < line["at"] < 1
    # Uma palavra que não parece em nada com a ouvida: a correção do usuário vale mesmo assim.
    fix = {"id": line["id"], "text": "Mudança!", "strong": "mudança"}
    changed = api.patch(url, json={"captions": [fix]}).json()
    assert changed["preview_outdated"] and changed["status"] == "draft"
    assert approve(api, changed).json()["error"]["code"] == "preview_outdated"
    work(settings)
    assert "Mudança!" in plan_words(db, made) and line["text"].split()[0] not in plan_words(
        db, made
    )
    fresh = now_is(api, made)
    assert fresh["version"]["number"] == 2 and fresh["captions"][1]["strong"] == "Mudança!"
    assert api.post(f"{url}/export").json()["error"]["code"] == "not_approved"
    assert approve(api, fresh).json()["status"] == "approved"
    assert api.get("/api/ready").json() == []
    assert api.post(f"{url}/export").status_code == 202
    work(settings)
    done = api.get("/api/ready").json()
    assert [c["id"] for c in done] == [made["id"]] and done[0]["project_name"] == "longo"
    final = api.get(done[0]["final_url"] + "&download=true")
    assert len(final.content) > 1000 and "attachment" in final.headers["content-disposition"]
    part = api.get(fresh["version"]["preview_url"], headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    # Mudar só o texto da rede derruba a aprovação, mas não pede outro vídeo.
    post = {"title": "Outro título", "description": "Uma\nduas", "hashtags": "um #dois"}
    after = api.patch(url, json={"youtube": post}).json()
    assert after["status"] == "ready" and after["approval_fell"] and not after["preview_outdated"]
    assert after["texts"]["youtube"]["hashtags"] == ["#um", "#dois"]
    assert after["title"] == "Outro título" and after["final_url"] is None
    assert after["texts"]["youtube"]["description"] == "Uma\nduas"
    assert api.get("/api/ready").json() == []
    assert api.get(done[0]["final_url"]).json()["error"]["code"] == "not_approved"
    # Aprovado de novo, o final já existente é aproveitado: é o mesmo vídeo.
    assert approve(api, after).json()["status"] == "exported"


@pytest.mark.parametrize(
    "change",
    [
        {"start": 11.0},
        {"end": 58.0},
        {"layout": "center"},
        {"style": "destaque"},
        {"hook": "Outro gancho"},
        {"youtube": {"title": "x", "description": "", "hashtags": ""}},
        {"tiktok": {"caption": "x", "hashtags": ""}},
    ],
)
def test_toda_edicao_derruba_a_aprovacao(api, made, change):
    assert approve(api, made).json()["status"] == "approved"
    after = api.patch(f"/api/clips/{made['id']}", json=change).json()
    assert after["approved_at"] is None and after["approval_fell"]
    assert after["preview_outdated"] == (not {"youtube", "tiktok"} & change.keys())


def test_salvar_sem_mudar_nada_mantem_a_aprovacao(api, made):
    approve(api, made)
    detail = now_is(api, made)
    same = {"start": detail["start"], "end": detail["end"], "hook": detail["hook"],
            "captions": [{k: c[k] for k in ("id", "text", "strong")} for c in detail["captions"]],
            "style": detail["style"], "layout": detail["layout"]}  # fmt: skip
    for network, field in (("youtube", "description"), ("tiktok", "caption")):
        text = detail["texts"][network]
        same[network] = {**text, "hashtags": " ".join(text["hashtags"]), field: text[field]}
    assert api.patch(f"/api/clips/{made['id']}", json=same).json()["status"] == "approved"


def test_banco_recusa_aprovar_e_adulterar(api, db, made):
    insert = """INSERT INTO approvals (clip_id, version_id, preview_sha256, plan_sha256,
                    source_sha256, texts_sha256, approved_at)
                SELECT clip_id, id, {}, plan_sha256, source_sha256, 't', 'agora'
                FROM clip_versions"""
    with pytest.raises(sqlite3.IntegrityError, match="not_approvable"):
        db.execute(insert.format("'outro'"))
    db.execute("UPDATE clips SET rejected_at = 'agora'")
    with pytest.raises(sqlite3.IntegrityError, match="not_approvable"):
        db.execute(insert.format("preview_sha256"))
    db.execute("UPDATE clips SET rejected_at = NULL")
    for sql in (
        "UPDATE clips SET end_s = end_s - 1",
        "UPDATE clips SET title = 'x'",
        "UPDATE clips SET rejected_at = 'agora'",
        "UPDATE clip_versions SET preview_sha256 = 'x'",
        "UPDATE clip_versions SET plan_json = '{}'",
        """INSERT INTO clip_versions (id, clip_id, number, plan_json, plan_sha256, source_sha256,
               created_at) SELECT 'n', clip_id, 9, '{}', 'p', 's', 'c' FROM clip_versions""",
    ):
        db.execute("BEGIN")
        db.execute(insert.format("preview_sha256"))
        with pytest.raises(sqlite3.IntegrityError, match="approval_is_fixed"):
            db.execute("UPDATE approvals SET texts_sha256 = 'x'")
        db.execute(sql)
        assert db.execute("SELECT revoked_at FROM approvals").fetchone()[0], sql
        with pytest.raises(sqlite3.IntegrityError, match="approval_is_fixed"):
            db.execute("UPDATE approvals SET revoked_at = NULL")
        db.execute("ROLLBACK")
    db.execute("UPDATE clips SET end_s = end_s - 1")
    with pytest.raises(sqlite3.IntegrityError, match="not_approvable"):
        db.execute(insert.format("preview_sha256"))


def test_aprovar_o_que_nao_esta_mais_na_tela(api, settings, db, made):
    api.patch(f"/api/clips/{made['id']}", json={"hook": "Outro"})
    work(settings)
    assert approve(api, made).json()["error"]["code"] == "clip_changed"
    fresh = now_is(api, made)
    path = db.execute("SELECT preview_path FROM clip_versions ORDER BY number DESC").fetchone()[0]
    original = Path(path).read_bytes()
    Path(path).write_bytes(b"trocado")
    assert approve(api, fresh).json()["error"]["code"] == "preview_changed"
    Path(path).write_bytes(original)
    assert approve(api, fresh).status_code == 200


def test_edicao_durante_a_geracao_nao_vale_como_previa(api, settings, made, monkeypatch):
    url = f"/api/clips/{made['id']}"
    real, hooks = worker.pipeline.exporter.render, []

    def slow(source, info, plan, *rest):
        hooks.append(plan["captions"]["hook"])
        if len(hooks) == 1:
            again = api.patch(url, json={"hook": "Segundo"}).json()
            assert again["preview_outdated"]
            assert again["version"]["number"] == 1  # A tela segue com a prévia antiga.
        real(source, info, plan, *rest)

    monkeypatch.setattr(worker.pipeline.exporter, "render", slow)
    api.patch(url, json={"hook": "Primeiro"})
    work(settings)
    assert hooks == ["Primeiro", "Segundo"]
    fresh = now_is(api, made)
    assert fresh["status"] == "ready" and fresh["hook"] == "Segundo"


def test_final_sai_do_plano_aprovado(api, settings, db, made, monkeypatch):
    approve(api, made)
    monkeypatch.setitem(captions.STYLES["limpo"], "size", 30)  # Atualização do programa.
    api.post(f"/api/clips/{made['id']}/export")
    work(settings)
    assert now_is(api, made)["status"] == "exported"
    assert db.execute("SELECT count(*) FROM clip_versions").fetchone()[0] == 1


def test_aprovacao_que_cai_na_fila_nao_gera_final(api, settings, db, made):
    approve(api, made)
    job = api.post(f"/api/clips/{made['id']}/export").json()["job_id"]
    api.post(f"/api/clips/{made['id']}/reject")
    work(settings)
    assert jobs.get(db, job)["error_code"] == "not_approved"
    assert now_is(api, made)["status"] == "rejected"
    assert approve(api, made).json()["error"]["code"] == "rejected"
    url = f"/api/projects/{made['project_id']}/render"
    assert api.post(url, json={"quality": "final"}).status_code == 409
    assert api.post(f"/api/clips/{made['id']}/reopen").json()["status"] == "ready"


def test_outro_site_nao_muda_nada(api, made):
    url = f"/api/clips/{made['id']}/approve"
    for headers in ({"Origin": "https://site.com"}, {"Origin": "http://127.0.0.1:9"},
                    {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):  # fmt: skip
        assert api.post(url, json=seen(made), headers=headers).status_code == 403
    assert now_is(api, made)["status"] == "ready"
    ok = {"Origin": "http://127.0.0.1", "Sec-Fetch-Site": "same-origin"}
    assert api.post(url, json=seen(made), headers=ok).status_code == 200


def test_ajustes_invalidos_explicam(api, made):
    url = f"/api/clips/{made['id']}"
    long_title = {"title": "a" * 101, "description": "", "hashtags": ""}
    for change, code in (
        ({"start": 50, "end": 20}, "invalid_range"),
        ({"end": 600}, "invalid_range"),
        ({"start": made["end"] - 1}, "invalid_range"),
        ({"hook": "a" * 90}, "text_too_long"),
        ({"youtube": long_title}, "text_too_long"),
        ({"youtube": long_title | {"title": " "}}, "text_missing"),
        ({"captions": [{"id": 9999, "text": "x"}]}, "caption_not_found"),
        ({"style": "inventado"}, "invalid_request"),
        ({"start": "NaN"}, "invalid_request"),
    ):
        assert api.patch(url, json=change).json()["error"]["code"] == code, change
    assert now_is(api, made)["status"] == "ready"
    assert api.get("/api/clips/nada").status_code == 404
    assert api.get("/api/versions/nada/preview").status_code == 404


def test_esticar_e_apagar_linha(api, settings, db, made):
    url = f"/api/clips/{made['id']}"
    detail = now_is(api, made)
    before = next(x for x in reversed(detail["around"]) if not x["inside"])
    wider = {"start": before["start"]} if before["start"] < made["start"] else {
        "end": before["end"]}  # fmt: skip
    first = detail["captions"][0]
    api.patch(url, json=wider | {"captions": [{"id": first["id"], "text": ""}]})
    work(settings)
    after = now_is(api, made)
    assert len(after["captions"]) > len(detail["captions"])
    words = plan_words(db, made)
    assert before["text"].split()[0] in words and first["text"].split()[0] not in words


def test_plano_antigo_e_refeito(api, settings, db, made):
    """Um plano da versão 2 dizia "camera" com a imagem inteira: não pode ser reaproveitado."""
    row = db.execute("SELECT id, plan_json FROM clip_versions").fetchone()
    plan = json.loads(row["plan_json"]) | {"version": 2, "loudness_lufs": -20}
    db.execute("UPDATE clip_versions SET plan_json = ? WHERE id = ?", (json.dumps(plan), row["id"]))
    db.commit()
    api.patch(f"/api/clips/{made['id']}", json={"hook": "Outro gancho"})
    work(settings)
    new = db.execute("SELECT plan_json FROM clip_versions ORDER BY number DESC").fetchone()
    assert json.loads(new["plan_json"])["loudness_lufs"] == -14


def test_aviso_da_conferencia_chega_na_tela(api, settings, made, monkeypatch):
    # O vídeo do teste é todo preto.
    assert [text[:23] for text in made["version"]["warnings"]] == ["Tela preta de 0:00,0 a "]
    monkeypatch.setattr("app.render.checks.warnings", lambda *_: ["Sem som."])
    api.patch(f"/api/clips/{made['id']}", json={"hook": "Outro gancho"})
    work(settings)
    after = now_is(api, made)
    assert after["version"]["warnings"] == ["Sem som."] and after["status"] == "ready"


def test_tirar_fala_encurta_o_video_e_derruba_a_aprovacao(api, settings, db, made):
    url = f"/api/clips/{made['id']}"
    approve(api, made)
    detail = now_is(api, made)
    gone = detail["captions"][8:16]  # Oito palavras seguidas: 2 segundos de fala.
    cut = [{"id": c["id"], "text": c["text"], "strong": c["strong"],
            "cut": [w["id"] for w in c["words"]]} for c in gone]  # fmt: skip
    changed = api.patch(url, json={"captions": cut}).json()
    assert changed["status"] == "draft" and changed["approval_fell"]
    work(settings)
    after = now_is(api, made)
    assert made["version"]["seconds"] - after["version"]["seconds"] == pytest.approx(2, abs=0.4)
    words = plan_words(db, made)
    assert not {c["text"] for c in gone} & set(words) and detail["captions"][16]["text"] in words
    assert all(w["cut"] for c in after["captions"][8:16] for w in c["words"])
    # Devolver a fala traz o vídeo de volta ao tamanho original.
    api.patch(url, json={"captions": [c | {"cut": []} for c in cut]})
    work(settings)
    assert now_is(api, made)["version"]["seconds"] == made["version"]["seconds"]
    everything = [{"id": c["id"], "text": c["text"], "cut": [w["id"] for w in c["words"]]}
                  for c in detail["captions"]]  # fmt: skip
    assert api.patch(url, json={"captions": everything}).json()["error"]["code"] == "nothing_left"
    stranger = [{"id": gone[0]["id"], "text": "x", "cut": [10**6]}]
    assert api.patch(url, json={"captions": stranger}).status_code == 409


def test_outro_idioma_deixa_a_fala_nova_pendente(api, settings, db, base):
    class English(FakeAI):
        def ask(self, model, system, prompt, schema, budget_usd, check_cancel, images=()):
            if schema is texts.SCHEMA:
                return type(
                    super().ask(model, system, prompt, schema, budget_usd, check_cancel, images)
                )(written(prompt, lambda _: "frase"), 0)
            return super().ask(model, system, prompt, schema, budget_usd, check_cancel, images)

    new = projects.NewProject("x", "file", str(base[1]), "own", "", "en")
    project, _ = projects.create(db, new, jobs.SelectOrder("opus", 2))
    work(settings, English({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]}))
    made = api.get(f"/api/projects/{project}/clips").json()[0]
    line = next(x for x in now_is(api, made)["around"] if x["start"] + x["end"] > 2 * made["end"])
    api.patch(f"/api/clips/{made['id']}", json={"end": line["end"]})
    work(settings)
    rows = {c["heard"]: c for c in now_is(api, made)["captions"]}
    new_line = rows[line["text"]]
    assert new_line["pending"] and new_line["text"] == ""
    assert set(plan_words(db, made)) == {"frase"}  # A fala original não é gravada em silêncio.
    fix = [{"id": new_line["id"], "text": "traduzida"}]
    api.patch(f"/api/clips/{made['id']}", json={"captions": fix})
    work(settings)
    assert "traduzida" in plan_words(db, made)
    rows = {c["heard"]: c for c in now_is(api, made)["captions"]}
    assert not rows[line["text"]]["pending"]


def test_projeto_mostra_o_andamento_e_contas_nao_fingem(api, made):
    project = api.get(f"/api/projects/{made['project_id']}").json()
    assert project["clips"]["total"] == project["clips"]["ready"] == 1
    assert project["duration"] == pytest.approx(60, abs=1)
    accounts = api.get("/api/accounts").json()
    states = {name: account["state"] for name, account in accounts.items()}
    assert states == {"youtube": "not_configured", "tiktok": "manual"}


def test_finais_de_todos_os_aprovados(api, settings, made):
    url = f"/api/projects/{made['project_id']}/export"
    assert api.post(url).json()["error"]["code"] == "not_approved"
    approve(api, made)
    assert api.post(url).status_code == 202
    work(settings)
    assert now_is(api, made)["status"] == "exported"
    assert api.post(url).status_code == 409


def test_pedidos_ao_mesmo_tempo(api, made):
    """A tela pede várias coisas juntas, e o FastAPI reparte o mesmo pedido entre threads."""
    urls = [f"/api/projects/{made['project_id']}/clips", f"/api/clips/{made['id']}"] * 60
    with ThreadPoolExecutor(12) as pool:
        answers = list(pool.map(lambda url: api.get(url).status_code, urls))
    assert answers == [200] * len(urls)
