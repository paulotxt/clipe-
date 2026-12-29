"""Postagem manual no TikTok: o programa prepara e anota, nunca envia."""

import sqlite3

import pytest
from test_publicacao import (  # noqa: F401
    api,
    approve,
    base,
    clip_id,
    exported,
    fake,
    settings,
)

from app.api import review as routes
from app.db.database import connect
from app.publishing import tiktok


def shown(api, clip_id):  # noqa: F811
    return api.get(f"/api/clips/{clip_id}/tiktok").json()


def mark(api, clip_id, sha, posted=True):  # noqa: F811
    return api.post(f"/api/clips/{clip_id}/tiktok", json={"final_sha256": sha, "posted": posted})


def edit(api, clip_id, caption, tags="#um"):  # noqa: F811
    body = {"tiktok": {"caption": caption, "hashtags": tags}}
    answer = api.patch(f"/api/clips/{clip_id}", json=body)
    assert answer.status_code == 200, answer.text


def test_conta_mostra_o_modo_real(api):  # noqa: F811
    assert api.get("/api/accounts").json()["tiktok"] == {"state": "manual"}


def test_marcar_e_desfazer_nao_enviam_nada(api, settings, clip_id):  # noqa: F811
    draft = shown(api, clip_id)
    assert draft["problem"] == "" and draft["marked_at"] is None
    assert draft["text"] == api.get(f"/api/clips/{clip_id}").json()["tiktok_text"]
    first = mark(api, clip_id, draft["final_sha256"]).json()["marked_at"]
    assert first and mark(api, clip_id, draft["final_sha256"]).json()["marked_at"] == first
    assert api.get("/api/ready").json()[0]["tiktok_marked_at"] == first
    with connect(settings.db_path) as db:
        assert db.execute("SELECT count(*) FROM publications").fetchone()[0] == 0
    assert mark(api, clip_id, draft["final_sha256"], False).json()["marked_at"] is None
    assert api.get("/api/ready").json()[0]["tiktok_marked_at"] is None


def test_sem_aprovacao_ou_com_outro_video_recusa(api, clip_id):  # noqa: F811
    sha = shown(api, clip_id)["final_sha256"]
    assert mark(api, clip_id, "outro").json()["error"]["code"] == "clip_changed"
    edit(api, clip_id, "Mudou")  # A aprovação cai.
    draft = shown(api, clip_id)
    assert "Aprove" in draft["problem"] and draft["final_sha256"] is None
    answer = mark(api, clip_id, sha)
    assert answer.status_code == 409 and answer.json()["error"]["code"] == "not_approved"


def test_video_que_sumiu(api, settings, clip_id):  # noqa: F811
    sha = shown(api, clip_id)["final_sha256"]
    for final in settings.data_dir.rglob("*final*.mp4"):
        final.unlink()
    assert "sumiu" in shown(api, clip_id)["problem"]
    assert mark(api, clip_id, sha).status_code == 409


def test_avisa_se_outra_versao_ja_foi_postada(api, settings, clip_id):  # noqa: F811
    with connect(settings.db_path) as db:
        db.execute(
            "INSERT INTO tiktok_marks VALUES ('antigo', ?, '2026-12-01T10:00:00Z')", (clip_id,)
        )
    draft = shown(api, clip_id)
    assert draft["marked_at"] is None and draft["older"]["final_sha256"] == "antigo"
    listed = api.get("/api/ready").json()
    assert len(listed) == 1 and listed[0]["tiktok_marked_at"] is None
    assert listed[0]["tiktok_older_marked_at"].startswith("2026-12-01")
    mark(api, clip_id, draft["final_sha256"])
    assert api.get("/api/ready").json()[0]["tiktok_older_marked_at"] is None
    assert mark(api, clip_id, "nenhum", False).json()["marked_at"]  # Hash errado não apaga nada.


def test_engano_se_desfaz_mesmo_sem_aprovacao(api, clip_id):  # noqa: F811
    sha = shown(api, clip_id)["final_sha256"]
    mark(api, clip_id, sha)
    edit(api, clip_id, "Mudou")
    assert shown(api, clip_id)["older"]["final_sha256"] == sha
    assert mark(api, clip_id, sha, False).json()["older"] is None


def test_mudar_so_o_texto_mantem_a_anotacao(api, clip_id):  # noqa: F811
    sha = shown(api, clip_id)["final_sha256"]
    mark(api, clip_id, sha)
    edit(api, clip_id, "Outro texto")
    clip = api.get(f"/api/clips/{clip_id}").json()
    assert approve(api, clip).status_code == 200
    again = shown(api, clip_id)
    assert again["final_sha256"] == sha and again["marked_at"]


@pytest.mark.parametrize(
    ("text", "warnings"),
    [
        ("a" * 2200, 0),
        ("a" * 2201, 1),
        ("😀" * 1100, 0),  # Cada um vale 2 na conta do TikTok.
        ("😀" * 1101, 1),
        ("oi #a #b #c #d #é", 0),
        ("oi #a #b #c #d #é #f", 1),
        ("o # sozinho não conta " * 6, 0),
    ],
)
def test_limites_viram_avisos(text, warnings):
    assert len(tiktok.text_warnings(text)) == warnings


def test_hashtag_escrita_no_texto_tambem_conta(api, clip_id):  # noqa: F811
    edit(api, clip_id, "Olha #a #b #c", "#d #e #f")
    assert "6 hashtags" in shown(api, clip_id)["warnings"][0]


def test_abrir_pasta_seleciona_o_video_final(api, clip_id, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(routes.subprocess, "Popen", calls.append)
    assert api.post(f"/api/clips/{clip_id}/folder").status_code == 200
    assert calls[0][1] == "/select," and calls[0][2].endswith(".mp4") and "final" in calls[0][2]


def test_mesmo_video_em_outro_corte_conta_como_postado(api, settings, clip_id):  # noqa: F811
    sha = shown(api, clip_id)["final_sha256"]
    with sqlite3.connect(settings.db_path) as db:  # Sem chave estrangeira: outro corte fictício.
        db.execute("INSERT INTO tiktok_marks VALUES (?, 'outro', '2026-12-01T10:00:00Z')", (sha,))
    db.close()
    assert shown(api, clip_id)["marked_at"] and api.get("/api/ready").json()[0]["tiktok_marked_at"]
    assert mark(api, clip_id, sha, False).json()["marked_at"] is None
    assert api.get("/api/ready").json()[0]["tiktok_marked_at"] is None
