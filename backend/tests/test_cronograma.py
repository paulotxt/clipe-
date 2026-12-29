"""Postar à mão no YouTube e planejar os dias. Nada aqui envia."""

from datetime import UTC, datetime, timedelta

from test_publicacao import (  # noqa: F401
    api,
    approve,
    base,
    clip_id,
    exported,
    fake,
    linked,
    publish,
    send,
    settings,
)

from app.db.database import connect


def plan(api, clip_id, days=1, platform="youtube", **changes):  # noqa: F811
    when = days if days is None else (datetime.now(UTC) + timedelta(days=days)).isoformat()
    item = {"clip_id": clip_id, "platform": platform, "planned_at": when} | changes
    return api.post("/api/schedule", json=[item])


def items(api):  # noqa: F811
    return {i["platform"]: i for i in api.get("/api/schedule").json()["items"]}


def test_sem_conexao_da_para_postar_a_mao(api, settings, clip_id):  # noqa: F811
    draft = api.get(f"/api/clips/{clip_id}/publish").json()
    assert draft["problem"] == "" and not draft["connected"] and draft["title"]
    answer = publish(api, clip_id)  # O envio automático segue recusado.
    assert answer.status_code == 409 and "Conecte" in answer.json()["error"]["message"]
    body = {"final_sha256": draft["final_sha256"], "posted": True}
    made = api.post(f"/api/clips/{clip_id}/youtube", json=body).json()
    assert made["marked_at"]
    assert api.get("/api/ready").json()[0]["youtube_marked_at"] == made["marked_at"]
    assert api.get("/api/ready").json()[0]["tiktok_marked_at"] is None
    post = api.get("/api/performance").json()["posts"][0]
    assert post["suggested_on"]["youtube"] and not post["suggested_on"]["tiktok"]
    wrong = api.post(f"/api/clips/{clip_id}/youtube", json=body | {"final_sha256": "outro"})
    assert wrong.status_code == 409
    undone = api.post(f"/api/clips/{clip_id}/youtube", json=body | {"posted": False}).json()
    assert undone["marked_at"] is None


def test_planejar_mudar_e_tirar_nao_enviam_nada(api, settings, clip_id):  # noqa: F811
    free = api.get("/api/schedule").json()["free"]
    assert [f["platform"] for f in free] == ["youtube", "tiktok"]
    made = plan(api, clip_id).json()
    assert made["items"][0]["state"] == "planned" and len(made["free"]) == 1
    first = made["items"][0]["planned_at"]
    assert api.get(f"/api/clips/{clip_id}/publish").json()["planned_at"] == first
    assert plan(api, clip_id, 3).json()["items"][0]["planned_at"] > first
    with connect(settings.db_path) as db:
        assert db.execute("SELECT count(*) FROM publications").fetchone()[0] == 0
    assert plan(api, clip_id, None).json()["items"] == []


def test_recusa_data_ruim_e_nao_grava_metade(api, clip_id):  # noqa: F811
    assert plan(api, clip_id, -1).status_code == 422
    assert plan(api, clip_id, planned_at="2030-01-01T10:00").status_code == 422  # Sem fuso.
    good = {"clip_id": clip_id, "platform": "tiktok", "planned_at": "2090-01-01T10:00:00Z"}
    bad = good | {"clip_id": "não existe"}
    assert api.post("/api/schedule", json=[good, bad]).status_code == 404
    assert items(api) == {}


def test_plano_acompanha_o_que_aconteceu(api, clip_id):  # noqa: F811
    plan(api, clip_id, platform="tiktok")
    plan(api, clip_id)
    sha = api.get(f"/api/clips/{clip_id}/tiktok").json()["final_sha256"]
    api.post(f"/api/clips/{clip_id}/tiktok", json={"final_sha256": sha, "posted": True})
    assert items(api)["tiktok"]["state"] == "posted"
    assert items(api)["youtube"]["state"] == "planned"
    api.patch(f"/api/clips/{clip_id}", json={"hook": "Outro"})  # A aprovação cai.
    lost = items(api)["youtube"]
    assert lost["state"] == "blocked" and "Aprove" in lost["problem"]
    assert plan(api, clip_id, 2).status_code == 409
    assert "tiktok" in items(api)


def test_projeto_apagado_sai_do_cronograma(api, clip_id):  # noqa: F811
    plan(api, clip_id)
    project = api.get(f"/api/clips/{clip_id}").json()["project_id"]
    assert api.delete(f"/api/projects/{project}").status_code == 200
    assert api.get("/api/schedule").json() == {"items": [], "free": []}


def test_agendado_pelo_youtube_aparece_sozinho(linked, settings, fake, clip_id):  # noqa: F811
    when = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert publish(linked, clip_id, publish_at=when).status_code == 202
    shown = items(linked)["youtube"]
    assert shown["planned_at"] == when and shown["state"] == "check"  # Ainda não confirmado.
    send(settings)
    with connect(settings.db_path) as db:
        db.execute("UPDATE publications SET next_check_at = '2020'")
    send(settings)
    assert items(linked)["youtube"]["state"] == "scheduled"
    assert [f["platform"] for f in linked.get("/api/schedule").json()["free"]] == ["tiktok"]
