"""Desempenho, referências, limpeza e cópia de segurança."""

import json
import os
import shutil
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_publicacao import (  # noqa: F401
    api,
    base,
    clip_id,
    exported,
    fake,
    linked,
    publish,
    send,
    settings,
)
from test_revisao import approve, work

from app import cli
from app.api import care
from app.core.errors import ClipperError
from app.db import backup, storage
from app.db.database import connect
from app.insights import performance
from app.publishing import sender
from app.worker.lock import WorkerLock

# ruff: noqa: F811


# Desempenho


def post(views, seconds=20.0, kind="dica", style="limpo", days=10, platform="youtube"):
    noted = date(2026, 12, 20)
    result = {"posted_on": (noted - timedelta(days)).isoformat(), "views": views,
              "noted_on": noted.isoformat()}  # fmt: skip
    return {"kind": kind, "style": style, "seconds": seconds,
            "results": {"youtube": None, "tiktok": None, platform: result}}  # fmt: skip


def test_poucos_dados_nao_viram_recomendacao():
    youtube, tiktok = performance.summary([post(1000)] * 4 + [post(10, 90)] * 3)
    assert youtube["used"] == 7 and youtube["tips"] == [] and tiktok["noted"] == 0


def test_diferenca_clara_vira_recomendacao_com_a_conta():
    found = [post(v) for v in (900, 1000, 5000)] + [post(v, 90) for v in (100, 200, 300, 400, 500)]
    youtube = performance.summary(found)[0]
    assert [t["feature"] for t in youtube["tips"]] == ["duração"]  # O resto é igual em todos.
    tip = youtube["tips"][0]
    assert (tip["median"], tip["count"], tip["others_median"], tip["others_count"]) == (
        1000, 3, 300, 5,
    )  # fmt: skip
    assert tip["group"] == "de até 30 segundos" and tip["date"] == "2026-12-20"


def test_diferenca_pequena_grupo_pequeno_e_video_novo_nao_contam():
    level = [post(100)] * 4 + [post(120, 90)] * 4
    assert performance.summary(level)[0]["tips"] == []
    tiny = [post(100)] * 7 + [post(9000, 90)] * 2
    assert performance.summary(tiny)[0]["tips"] == []
    fresh = [post(100)] * 5 + [post(9000, 90, days=6)] * 5
    assert performance.summary(fresh)[0]["used"] == 5
    assert performance.summary([post(0)] * 4 + [post(0, 90)] * 4)[0]["tips"] == []


def test_as_redes_nao_se_misturam():
    mixed = [post(9000)] * 4 + [post(10, 90, platform="tiktok")] * 4
    assert all(p["tips"] == [] and p["used"] == 4 for p in performance.summary(mixed))


def note(api, sha, **changes):
    body = {"platform": "tiktok", "final_sha256": sha, "posted_on": "2026-12-01", "views": 1234}
    return api.put("/api/performance", json=body | changes)


def test_anotar_corrigir_e_apagar(api):
    shown = api.get("/api/performance").json()["posts"]
    assert len(shown) == 1 and shown[0]["results"] == {"youtube": None, "tiktok": None}
    sha = shown[0]["final_sha256"]
    assert note(api, sha).json()["posts"][0]["results"]["tiktok"]["views"] == 1234
    assert note(api, sha, views=9).json()["posts"][0]["results"]["tiktok"]["views"] == 9
    tomorrow = (date.today() + timedelta(1)).isoformat()
    assert note(api, sha, posted_on=tomorrow).status_code == 422
    assert note(api, sha, views=-1).status_code == 422
    assert note(api, sha, platform="outra").status_code == 422
    assert note(api, "inventado").status_code == 404
    erased = api.request(
        "DELETE", "/api/performance", json={"platform": "tiktok", "final_sha256": sha}
    )
    assert erased.json()["posts"][0]["results"]["tiktok"] is None


# Referências


def refs(api):
    return api.get("/api/performance").json()["references"]


def test_modelo_de_referencias_vale_e_mostra_o_que_esta_velho(api):
    found = refs(api)
    assert found["problems"] == [] and len(found["items"]) == 4
    assert found["items"][0]["outdated"]  # Página de 2025.


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"fonte": ""}, "fonte"),
        ({"data": "ontem"}, "data"),
        ({"data": "2999-01-01"}, "futuro"),
        ({"link": "javascript:alert(1)"}, "link"),
        ({"link": "https://["}, "link"),
        ({"dica": 3}, "dica"),
    ],
)
def test_referencia_com_problema_fica_de_fora(api, settings, change, why):
    good = {"dica": "a", "rede": "b", "fonte": "c", "link": "https://d.e", "data": "2026-12-01"}
    text = json.dumps([good, good | change, "solto"])
    (settings.data_dir / "referencias.json").write_text(text, encoding="utf-8-sig")
    found = refs(api)
    assert len(found["items"]) == 1 and len(found["problems"]) == 2 and why in found["problems"][0]


@pytest.mark.parametrize("text", ["", "{", "{}", "[" * 100_000, "\udcff"])
def test_arquivo_estragado_avisa_sem_quebrar(api, settings, text):
    file = settings.data_dir / "referencias.json"
    file.write_bytes(text.encode("utf-8", "surrogateescape"))
    found = refs(api)
    assert found["items"] == [] and "Não consegui ler" in found["problems"][0]
    assert file.read_bytes() == text.encode("utf-8", "surrogateescape")  # Nunca sobrescreve.


# Limpeza


def test_mostra_quanto_ocupa_cada_pasta_do_programa(api, settings):
    (settings.data_dir / "avaliacao").mkdir()
    (settings.data_dir / "avaliacao" / "x.mp4").write_bytes(b"a" * 5000)
    shown = api.get("/api/storage").json()
    sizes = {f["folder"]: f["bytes"] for f in shown["folders"]}
    assert set(sizes) == {"avaliacao", "janela", "copias", "ia", "logs"}
    assert sizes["avaliacao"] == 5000 and sizes["janela"] == 0
    with connect(settings.db_path) as db:
        kept = settings.data_dir / "avaliacao"
        assert not any(i.path.is_relative_to(kept) for i in storage.cleanable(settings, db))


def files(settings):
    return {p for p in settings.data_dir.rglob("*") if p.is_file() and ".db" not in p.name}


def clean(api):
    token = api.get("/api/storage").json()["cleanable"]["token"]
    return api.post("/api/storage/clean", json={"token": token})


def test_limpeza_poupa_o_que_esta_em_uso(api, settings, base, clip_id):
    movie = base[1]
    before = files(settings)
    api.patch(f"/api/clips/{clip_id}", json={"hook": "Outro gancho"})  # Versão 2.
    work(settings)
    clip = api.get(f"/api/clips/{clip_id}").json()
    assert approve(api, clip).json()["status"] == "approved"
    api.post(f"/api/clips/{clip_id}/export")
    work(settings)
    with connect(settings.db_path) as db:
        items = storage.cleanable(settings, db)
    assert sorted(i.kind for i in items) == ["audio", "old", "old"]
    size = sum(i.size for i in items)
    assert clean(api).json() == {"freed": size, "skipped": 0}
    gone = before - files(settings)
    assert len(gone) == 4 and movie.is_file()  # Prévia e final antigos, áudio e a marca dele.
    after = api.get(f"/api/clips/{clip_id}").json()
    assert after["status"] == "exported"  # A aprovação da versão atual continua de pé.
    assert api.get(after["final_url"]).status_code == 200
    assert api.get(after["version"]["preview_url"]).status_code == 200
    assert api.get("/api/storage").json()["cleanable"]["bytes"] == 0
    # E o que saiu se refaz: outra edição extrai o áudio de novo.
    api.patch(f"/api/clips/{clip_id}", json={"start": clip["start"] + 1})
    work(settings)
    assert api.get(f"/api/clips/{clip_id}").json()["status"] == "ready"


def test_limpeza_recusa_lista_diferente_da_que_a_tela_mostrou(api, settings):
    before = files(settings)
    assert api.post("/api/storage/clean", json={"token": "velho"}).status_code == 409
    assert files(settings) == before


def test_audio_fica_se_o_original_sumiu_ou_ha_corte_em_revisao(api, settings, clip_id):
    def kinds():
        with connect(settings.db_path) as db:
            return [i.kind for i in storage.cleanable(settings, db)]

    assert kinds() == ["audio"]
    with connect(settings.db_path) as db:
        db.execute("UPDATE projects SET source_size = source_size + 1")
        assert kinds() == []
        db.execute("UPDATE projects SET source_size = source_size - 1")
    assert kinds() == ["audio"]
    api.post(f"/api/clips/{clip_id}/reopen")
    assert kinds() == []


def test_final_de_envio_em_andamento_nao_sai(linked, settings, clip_id):
    publish(linked, clip_id)
    with connect(settings.db_path) as db:
        db.execute("UPDATE publications SET status = 'uncertain'")
    linked.patch(f"/api/clips/{clip_id}", json={"hook": "Outro"})
    work(settings)
    with connect(settings.db_path) as db:
        old = [i.quality for i in storage.cleanable(settings, db) if i.kind == "old"]
    assert old == ["preview"]


def test_caminho_de_fora_da_pasta_nunca_sai(api, settings, clip_id, tmp_path):
    outside = tmp_path / "meu.mp4"
    outside.write_bytes(b"x")
    api.patch(f"/api/clips/{clip_id}", json={"hook": "Outro"})
    work(settings)
    with connect(settings.db_path) as db:
        db.execute("UPDATE clip_versions SET final_path = ? WHERE number = 1", (str(outside),))
        assert all(i.path != outside.resolve() for i in storage.cleanable(settings, db))


def test_arquivo_aberto_e_pulado(api, settings, clip_id):
    api.patch(f"/api/clips/{clip_id}", json={"hook": "Outro"})
    work(settings)
    with connect(settings.db_path) as db:
        item = next(i for i in storage.cleanable(settings, db) if i.quality == "preview")
    with item.path.open("rb"):
        assert clean(api).json()["skipped"] == 1
    assert item.path.is_file()
    with connect(settings.db_path) as db:
        assert item.path in {i.path for i in storage.cleanable(settings, db)}


def test_apagar_projeto_mantem_historico_e_trava(linked, settings, base, clip_id):
    publish(linked, clip_id)
    project = linked.get("/api/projects").json()[0]["id"]
    assert linked.delete(f"/api/projects/{project}").json()["error"]["code"] == "sending"
    send(settings)
    answer = linked.delete(f"/api/projects/{project}").json()
    assert answer["freed"] > 0 and answer["left"] == 0
    assert not settings.project_dir(project).exists() and base[1].is_file()
    assert linked.get("/api/projects").json() == [] and linked.get("/api/ready").json() == []
    for path in (f"/api/projects/{project}", f"/api/clips/{clip_id}"):
        assert linked.get(path).status_code == 404
    assert linked.get(f"/api/projects/{project}/clips").status_code == 404
    assert len(linked.get("/api/publications").json()) == 1
    assert linked.get("/api/performance").json()["posts"]
    with connect(settings.db_path) as db:
        job = db.execute("SELECT id FROM jobs WHERE status = 'done' LIMIT 1").fetchone()["id"]
        db.execute("UPDATE jobs SET status = 'failed' WHERE id = ?", (job,))
        assert not db.execute("SELECT 1 FROM approvals WHERE revoked_at IS NULL").fetchone()
    assert linked.post(f"/api/projects/{project}/previews").status_code == 404
    assert linked.post(f"/api/jobs/{job}/retry").status_code == 404


def test_apagar_projeto_com_tarefa_recusa(api, settings, clip_id):
    project = api.get("/api/projects").json()[0]["id"]
    api.post(f"/api/projects/{project}/selection", json={})
    assert api.delete(f"/api/projects/{project}").json()["error"]["code"] == "job_active"
    assert settings.project_dir(project).is_dir()
    with connect(settings.db_path) as db:
        assert storage.cleanable(settings, db) == []


def test_sobra_de_projeto_apagado_sai_na_limpeza(api, settings):
    project = api.get("/api/projects").json()[0]["id"]
    final = next(settings.project_dir(project).rglob("*final*.mp4"))
    with final.open("rb"):
        assert api.delete(f"/api/projects/{project}").json()["left"] > 0
    assert final.is_file()
    assert clean(api).json()["skipped"] == 0
    assert not settings.project_dir(project).exists()


# Cópia de segurança


def test_copia_automatica_uma_por_dia_e_so_dez(api, settings):
    backup.automatic(settings)
    first = backup.last(backup.folder(settings))
    backup.automatic(settings)
    assert backup.last(backup.folder(settings)) == first
    for n in range(12):
        (first.parent / f"clipper-2020-01-{n + 1:02d}-000000.db").write_bytes(b"")
    (first.parent / "trocado-2020-01-01-000000.db").write_bytes(b"")
    with connect(settings.db_path) as db:
        db.execute("PRAGMA user_version = 7")  # Formato antigo: copia antes de mudar.
        shutil.move(first, first.with_name("clipper-2020-02-01-000000.db"))
    backup.automatic(settings)
    kept = sorted(p.name for p in first.parent.glob("*.db"))
    assert len(kept) == 11 and "trocado-2020-01-01-000000.db" in kept


def test_copia_em_outra_pasta(api, tmp_path, monkeypatch):
    monkeypatch.setattr(care, "pick", lambda kind: str(tmp_path) if kind == "folder" else None)
    made = Path(api.post("/api/backup").json()["path"])
    assert made.parent == tmp_path
    with sqlite3.connect(made) as db:
        assert db.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
    db.close()
    monkeypatch.setattr(care, "pick", lambda _: None)
    assert api.post("/api/backup").json() == {"path": None}
    blocked = tmp_path / "arquivo"
    blocked.write_text("não é pasta")
    monkeypatch.setattr(care, "pick", lambda _: str(blocked))
    assert api.post("/api/backup").json()["error"]["code"] == "backup_failed"


def test_restaurar_nao_deixa_nada_andar_sozinho(linked, settings, fake, clip_id, tmp_path):
    publish(linked, clip_id)  # Na fila quando a cópia é feita.
    project = linked.get("/api/projects").json()[0]["id"]
    linked.post(f"/api/projects/{project}/selection", json={})
    copy = backup.make(settings, tmp_path)
    linked.post(f"/api/publications/{linked.get('/api/publications').json()[0]['id']}/cancel")
    aside = backup.restore(settings, copy).aside
    row = linked.get("/api/publications").json()[0]
    assert row["status"] == "uncertain" and "restaurado" in row["message"]
    assert linked.get(f"/api/clips/{clip_id}").json()["status"] == "ready"  # Aprovar de novo.
    assert linked.get(f"/api/projects/{project}").json()["job"]["status"] == "cancelled"
    while sender.run_once(settings, lambda _: None):
        pass
    assert fake.sessions == {} and fake.videos == {}
    with connect(aside) as db:  # O banco trocado ficou inteiro, com o que veio depois da cópia.
        assert db.execute("SELECT status FROM publications").fetchone()[0] == "cancelled"
    backup.restore(settings, aside)  # E dá para voltar a ele.
    assert linked.get("/api/publications").json()[0]["status"] == "cancelled"


def transcript(settings, project):
    return settings.project_dir(project) / "transcript" / "transcript.json"


def test_transcricao_vai_na_copia_e_volta_so_se_faltar(api, settings, clip_id, tmp_path):
    project = api.get("/api/projects").json()[0]["id"]
    file = transcript(settings, project)
    original = file.read_bytes()
    copy = backup.make(settings, tmp_path)
    file.write_text('{"outra": 1}', encoding="utf-8")
    assert backup.restore(settings, copy).transcripts == 0
    assert file.read_text("utf-8") == '{"outra": 1}'  # A que existe nunca é trocada.

    shutil.rmtree(settings.project_dir(project))
    with sqlite3.connect(copy) as db:  # Cópia feita quando os dados moravam em outra pasta.
        db.execute("UPDATE transcripts SET path = 'X:/antiga/transcript.json'")
    db.close()
    found = backup.restore(settings, copy)
    assert (found.transcripts, found.failed) == (1, 0) and file.read_bytes() == original
    assert api.get(f"/api/projects/{project}/transcript").status_code == 200
    assert api.get(f"/api/clips/{clip_id}").json()["captions"]
    with connect(settings.db_path) as db:
        assert db.execute("SELECT path FROM transcripts").fetchone()[0] == str(file)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
    assert backup.TRANSCRIPTS not in tables  # O banco em uso fica como era.


def test_copia_antiga_sem_transcricoes_continua_valendo(api, settings, tmp_path):
    project = api.get("/api/projects").json()[0]["id"]
    copy = backup.make(settings, tmp_path)
    with sqlite3.connect(copy) as db:
        db.execute(f"DROP TABLE {backup.TRANSCRIPTS}")
    db.close()
    transcript(settings, project).unlink()
    assert backup.restore(settings, copy).transcripts == 0
    assert api.get("/api/projects").json()[0]["id"] == project


def test_transcricao_estragada_ou_de_fora_da_pasta_nao_volta(api, settings, tmp_path):
    project = api.get("/api/projects").json()[0]["id"]
    copy = backup.make(settings, tmp_path)
    with sqlite3.connect(copy) as db:
        good = db.execute(f"SELECT data FROM {backup.TRANSCRIPTS}").fetchone()[0]
        db.execute(f"UPDATE {backup.TRANSCRIPTS} SET data = ?", (b"lixo",))
        db.execute(f"INSERT INTO {backup.TRANSCRIPTS} VALUES ('../../fora', ?)", (good,))
    db.close()
    transcript(settings, project).unlink()
    assert backup.restore(settings, copy).transcripts == 0
    assert not list(tmp_path.rglob("transcript.json"))
    assert not (settings.data_dir / "fora").exists() and not transcript(settings, project).exists()


def test_transcricao_que_nao_grava_nao_desfaz_a_restauracao(api, settings, tmp_path):
    project = api.get("/api/projects").json()[0]["id"]
    copy = backup.make(settings, tmp_path)
    folder = transcript(settings, project).parent
    shutil.rmtree(folder)
    folder.write_text("um arquivo no lugar da pasta")
    found = backup.restore(settings, copy)
    assert (found.transcripts, found.failed) == (0, 1)
    assert api.get("/api/projects").json()[0]["id"] == project


# Segunda pasta


@pytest.fixture
def second(api, tmp_path, monkeypatch):
    """Um "HD externo" já escolhido, com arquivos do usuário dentro."""
    drive = tmp_path / "HD"
    drive.mkdir()
    (drive / "clipper-2001-01-01-000000.db").write_text("do usuário")
    monkeypatch.setattr(care, "pick", lambda _: str(drive))
    shown = api.post("/api/backup/second").json()["second"]
    assert shown["last"] and shown["error"] == ""
    return Path(shown["folder"])


def age(file):
    """Finge que a cópia é de dois dias atrás."""
    old = file.stat().st_mtime - 2 * 86400
    os.utime(file, (old, old))
    file.rename(file.with_name("clipper-2020-03-01-000000.db"))


def test_segunda_copia_diaria_so_mexe_na_propria_pasta(settings, second):
    assert second.parent.name == "HD" and len(list(second.iterdir())) == 1
    backup.automatic_second(settings)
    assert len(list(second.iterdir())) == 1  # Uma por dia.
    age(backup.last(second))
    mine = second / "clipper-casamento.db"
    mine.write_text("do usuário")
    for n in range(12):
        (second / f"clipper-2020-01-{n + 1:02d}-000000.db").write_bytes(b"")
    shutil.move(backup.last(second), second / "clipper-2020-02-01-000000.db")
    backup.automatic_second(settings)
    names = {p.name for p in second.iterdir()}
    assert mine.read_text() == "do usuário" and len(names - {mine.name}) == backup.KEEP
    assert "clipper-2020-01-01-000000.db" not in names and "clipper-2020-02-01-000000.db" in names
    assert (second.parent / "clipper-2001-01-01-000000.db").read_text() == "do usuário"


def test_hd_desligado_avisa_e_copia_na_proxima(api, settings, second, monkeypatch, capsys):
    first = api.get("/api/backup").json()["second"]["last"]
    away = second.parent.with_name("desligado")
    age(backup.last(second))
    second.parent.rename(away)
    cli._backup(settings)
    assert str(second) in capsys.readouterr().err
    shown = api.get("/api/backup").json()
    assert "HD" in shown["second"]["error"] and shown["second"]["last"] == first
    assert shown["last"] and not second.parent.exists()  # A cópia local saiu; nada foi criado.
    away.rename(second.parent)
    cli._backup(settings)
    assert api.get("/api/backup").json()["second"]["error"] == ""
    assert len(list(second.iterdir())) == 2


def test_falha_na_copia_local_nao_impede_a_segunda(settings, second):
    age(backup.last(second))
    (settings.data_dir / "copias").write_text("um arquivo no lugar da pasta")
    cli._backup(settings)
    assert len(list(second.iterdir())) == 2


def test_segunda_pasta_dentro_dos_dados_e_recusada_e_da_para_desligar(
    api, settings, second, monkeypatch
):
    monkeypatch.setattr(care, "pick", lambda _: str(settings.data_dir))
    assert api.post("/api/backup/second").json()["error"]["code"] == "same_folder"
    monkeypatch.setattr(care, "pick", lambda _: None)  # Cancelar a janela não muda nada.
    assert api.post("/api/backup/second").json()["second"]["folder"] == str(second)
    monkeypatch.setattr(care, "pick", lambda _: str(second))  # Escolher a própria subpasta.
    assert api.post("/api/backup/second").json()["second"]["folder"] == str(second)
    assert api.delete("/api/backup/second").json()["second"] is None
    assert list(second.iterdir())  # As cópias feitas ficam.


def test_restaurar_recusa_arquivo_ruim_e_programa_aberto(settings, tmp_path):
    before = settings.db_path.read_bytes()
    bad = tmp_path / "foto.db"
    bad.write_bytes(b"nada disso" * 100)
    other = tmp_path / "outro.db"
    with sqlite3.connect(other) as db:
        db.execute("CREATE TABLE x (y)")
    db.close()
    newer = backup.make(settings, tmp_path)
    with sqlite3.connect(newer) as db:
        db.execute("PRAGMA user_version = 999")
    db.close()
    codes = {bad: "bad_backup", other: "bad_backup", newer: "newer_backup",
             tmp_path / "nada.db": "file_not_found"}  # fmt: skip
    for file, code in codes.items():
        with pytest.raises(ClipperError) as error:
            backup.restore(settings, file)
        assert error.value.code == code
    lock = WorkerLock(settings.data_dir)
    assert lock.acquire()
    with pytest.raises(ClipperError, match="Feche o Clipper"):
        backup.restore(settings, newer)
    lock.release()
    assert settings.db_path.read_bytes() == before


def test_troca_que_falha_devolve_o_banco(settings, tmp_path, monkeypatch):
    copy = backup.make(settings, tmp_path)
    with connect(settings.db_path) as db:
        db.execute("UPDATE projects SET name = 'depois da cópia'")
    real = backup.replace

    def broken(source, target):
        if source.name == "restaurando.db":
            raise PermissionError
        real(source, target)

    monkeypatch.setattr(backup, "replace", broken)
    with pytest.raises(ClipperError, match="Nada mudou"):
        backup.restore(settings, copy)
    with connect(settings.db_path) as db:
        assert db.execute("SELECT name FROM projects").fetchone()[0] == "depois da cópia"
    assert not (settings.data_dir / "restaurando.db").exists()


def test_restaurar_com_banco_atual_estragado(settings, tmp_path, monkeypatch, capsys):
    copy = backup.make(settings, tmp_path)
    settings.db_path.write_bytes(b"estragado" * 1000)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "_running", lambda _url: False)
    monkeypatch.setattr("sys.argv", ["clipper", "servir"])
    assert cli.main() == 1 and "com defeito" in capsys.readouterr().err
    monkeypatch.setattr("sys.argv", ["clipper", "restaurar", str(copy)])
    monkeypatch.setattr("builtins.input", lambda _: "não")
    assert cli.main() == 1 and settings.db_path.read_bytes().startswith(b"estragado")
    monkeypatch.setattr("builtins.input", lambda _: "RESTAURAR")
    assert cli.main() == 0
    with connect(settings.db_path) as db:
        assert db.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
    assert (
        next((settings.data_dir / "copias").glob("trocado-*.db")).read_bytes()[:9] == b"estragado"
    )


def test_corte_volta_de_copia_anterior_a_limpeza(api, settings, clip_id, tmp_path):
    """A cópia aponta para vídeos que a limpeza já apagou: não aprova, e editar refaz."""
    copy = backup.make(settings, tmp_path)
    api.patch(f"/api/clips/{clip_id}", json={"hook": "Outro"})
    work(settings)
    clean(api)
    backup.restore(settings, copy)
    clip = api.get(f"/api/clips/{clip_id}").json()
    assert api.get(clip["version"]["preview_url"]).status_code == 404
    assert approve(api, clip).status_code >= 400
    api.patch(f"/api/clips/{clip_id}", json={"hook": "Refeito"})
    work(settings)
    clip = api.get(f"/api/clips/{clip_id}").json()
    assert api.get(clip["version"]["preview_url"]).status_code == 200
    assert approve(api, clip).json()["status"] == "approved"
