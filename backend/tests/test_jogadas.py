import json

import cv2
import numpy as np
import pytest
from conftest import FakeEngine, ffmpeg, write_wav
from fastapi.testclient import TestClient
from test_pipeline import NoCancel
from test_revisao import approve
from test_selecao import FakeAI, Ledger, fake_claude, select  # noqa: F401

from app.analysis import plays, prompts, selector
from app.analysis.lines import Line
from app.api.main import create_app
from app.core.errors import ClipperError
from app.db import jobs, projects, review, selections
from app.editing import plan as editing
from app.worker import main as worker

SECONDS = 200


@pytest.fixture(scope="module")
def game(tmp_path_factory):
    """Imagem parada e som baixo, com um estouro em 60 s e muito movimento em 140 s."""
    folder = tmp_path_factory.mktemp("jogo")
    noise = np.random.default_rng(1).normal(0, 0.01, 16000 * SECONDS)
    noise[60 * 16000 : 63 * 16000] *= 30
    write_wav(folder / "a.wav", noise.clip(-1, 1))
    ffmpeg("-f", "lavfi", "-i",
           f"nullsrc=s=320x180:r=10:d={SECONDS},format=gray,"
           "geq=lum='if(between(T,140,146),255*mod(floor(T),2),90)',format=yuv420p",
           "-i", str(folder / "a.wav"), "-c:v", "libx264", "-preset", "ultrafast", "-g", "10",
           "-c:a", "aac", str(folder / "v.mp4"))  # fmt: skip
    return folder / "v.mp4", folder / "a.wav"


def seen(n, first, last, ok=True, note=7, **kw):
    return {"momento": n, "aprovado": ok, "primeiro": first, "ultimo": last, "visto": "Ele foge.",
            "gancho": "g", "titulo": f"t{n}", "parecer": "p", "nota": note} | kw  # fmt: skip


def line(n, start, end, text="oi"):
    return Line(n, n - 1, n - 1, start, end, text)


def looked(count, lines=()):
    return [plays.Look(100.0 * i, 24, b"%d" % i, list(lines)) for i in range(count)]


def chooser(ai, folder, budget=5.0):
    return selector.Selector(ai, "opus", folder, Ledger(budget), NoCancel(), "Vídeo")


def test_olha_onde_o_som_ou_a_imagem_muda_e_ha_pouca_fala(game):
    source, audio = game
    found = plays.where(source, audio, [], SECONDS, NoCancel())
    assert len(found) >= 2
    assert any(s <= 60 < s + plays.WINDOW for s in found)
    assert any(s <= 140 < s + plays.WINDOW for s in found)
    assert all(0 <= s <= SECONDS - plays.WINDOW for s in found)
    talk = [line(i + 1, i * 5, i * 5 + 4.9) for i in range(40)]
    assert plays.where(source, audio, talk, SECONDS, NoCancel()) == []


def test_folha_tem_os_quadros_da_janela(game):
    look = plays.look(game[0], 130, [line(1, 135, 137, "corre"), line(2, 20, 22)], SECONDS,
                      NoCancel())  # fmt: skip
    assert look.count == plays.FRAMES and [x.text for x in look.lines] == ["corre"]
    sheet = cv2.imdecode(np.frombuffer(look.picture, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert sheet.shape == (720, 1920)
    middle = sheet[90::180, 160::320].reshape(-1)
    # Quadro n mostra o segundo 130 + 2 (n - 1): o movimento vai de 140 a 146.
    assert abs(int(middle[5]) - int(middle[2])) > 40 and abs(int(middle[12]) - int(middle[2])) < 10
    assert plays.look(game[0], SECONDS - 8, [], SECONDS, NoCancel()) is None


def test_quadros_viram_segundos_sem_partir_a_fala(tmp_path):
    said = [line(1, 5, 9), line(2, 29, 33)]
    ai = FakeAI({"momentos": [seen(1, 4, 15), seen(2, 1, 9, ok=False)]})
    good, missed = chooser(ai, tmp_path).see(looked(2), said, 500)
    assert [(p.start, p.end) for p in good] == [(4.9, 33.2)]  # Seria de 6 a 30.
    assert [x["title"] for x in missed] == ["t2"]


def test_jogada_curta_cresce_e_repetida_ou_demais_sai(tmp_path):
    items = [seen(1, 23, 24), seen(2, 3, 4), *(seen(n, 1, 10) for n in range(3, 7))]
    good, missed = chooser(FakeAI({"momentos": items}), tmp_path).see(looked(6), [], 900)
    assert len(good) == plays.MAX_PLAYS and len(missed) == 2
    assert all(p.end - p.start >= prompts.MIN_SECONDS for p in good)
    assert good[0].end == 49 and good[1].start == 104
    same = [plays.Look(0.0, 24, b"a", []), plays.Look(6.0, 24, b"b", [])]
    ai = FakeAI({"momentos": [seen(1, 5, 15), seen(2, 2, 12)]})
    assert len(chooser(ai, tmp_path).see(same, [], 900)[0]) == 1


@pytest.mark.parametrize("bad", [
    [seen(1, 0, 9)], [seen(1, 9, 25)], [seen(1, 9, 3)], [seen(2, 1, 9)], [seen(1, 1, 9, nota=11)],
    [seen(1, 1, 9, visto=" ")], [],
])  # fmt: skip
def test_resposta_ruim_e_refeita(tmp_path, bad):
    ai = FakeAI({"momentos": bad}, {"momentos": [seen(1, 1, 9)]})
    assert len(chooser(ai, tmp_path).see(looked(1), [], 500)[0]) == 1
    assert "recusada" in ai.prompts[1]


def test_imagem_conta_no_teto_e_na_resposta_guardada(tmp_path):
    ok = {"momentos": [seen(1, 1, 9)]}
    ai = FakeAI(ok, ok)
    one = chooser(ai, tmp_path)
    one.see(looked(1), [], 500)
    one.see(looked(1), [], 500)
    assert len(ai.prompts) == 1  # Mesmos quadros: vale a resposta guardada.
    one.see([plays.Look(0.0, 24, b"outro", [])], [], 500)
    assert len(ai.prompts) == 2
    many = {"momentos": [seen(n, 1, 9, ok=False) for n in range(1, 21)]}
    with pytest.raises(ClipperError) as error:
        chooser(FakeAI(many), tmp_path, budget=0.3).see(looked(20), [], 5000)
    assert error.value.code == "budget_reached"
    assert one.estimate([], 20) > one.estimate([], 1) > one.estimate([]) == 0


def test_claude_recebe_as_imagens(fake_claude):  # noqa: F811
    ai = fake_claude(
        "m=json.loads(prompt)\nprint(json.dumps({'type':'system'}))\n"
        "print(json.dumps({'type':'result','subtype':'success','total_cost_usd':0.1,"
        "'structured_output':{'args':sys.argv[1:],'m':m}}))"
    )
    answer = ai.ask("opus", "s", "ação", plays.SCHEMA, 1.0, lambda: None, [b"a", b"b"])
    content = answer.data["m"]["message"]["content"]
    assert answer.cost_usd == 0.1 and content[0]["text"] == "ação"
    assert [c["source"]["data"] for c in content[1:]] == ["YQ==", "Yg=="]
    args = answer.data["args"]
    assert args[args.index("--input-format") + 1] == "stream-json"


def test_erro_do_claude_com_imagem_continua_claro(fake_claude):  # noqa: F811
    reply = json.dumps({"type": "result", "is_error": True, "api_error_status": 429})
    ai = fake_claude(f"print(json.dumps({{'type':'system'}}))\nprint({reply!r}); sys.exit(1)")
    with pytest.raises(ClipperError) as error:
        ai.ask("opus", "s", "x", plays.SCHEMA, 1.0, lambda: None, [b"a"])
    assert error.value.code == "ai_limit"


class Silent(FakeEngine):
    def transcribe(self, audio, language):
        return iter(())


class OneLine(FakeEngine):
    def transcribe(self, audio, language):
        words = [{"text": f"p{i}", "start": 50 + i, "end": 50.8 + i, "probability": 1.0}
                 for i in range(3)]  # fmt: skip
        if self.blocks == 0:
            yield {"text": "p", "words": words}
        self.blocks += 1


@pytest.mark.parametrize("engine", [Silent, OneLine])
def test_video_sem_fala_vai_da_escolha_ao_final(settings, db, game, engine):
    new = projects.NewProject("jogo", "file", str(game[0]), "own", "", "pt")
    project, job = projects.create(db, new, jobs.SelectOrder("opus", 2, plays=True))
    heard = engine()

    class Eyes(FakeAI):
        def ask(self, model, system, prompt, schema, budget_usd, check_cancel, images=()):
            if schema is plays.SCHEMA:
                self.answers = [{"momentos": [seen(n, 1, 20, ok=n == 1)
                                              for n in range(1, len(images) + 1)]}]  # fmt: skip
            return super().ask(model, system, prompt, schema, budget_usd, check_cancel, images)

    ai = Eyes()
    worker.run_one(settings, lambda name: heard, ai)
    assert jobs.get(db, job)["status"] == "done", jobs.get(db, job)["message"]
    data = selections.latest(db, project)
    (clip,) = data["clips"]
    assert clip["kind"] == plays.KIND and clip["risks"] == plays.RISK
    assert "O que se vê: Ele foge." in ai.prompts[-1]
    jobs.create(db, project, jobs.RenderOrder("preview", "center"))
    worker.run_one(settings, lambda name: heard, None)
    version = review.current(db, project)[0]["version"]
    made = selections.latest(db, project)["clips"][0]["version"]["plan"]
    assert version["preview_url"] and len(made["keep"]) == 1  # O silêncio da jogada fica.
    review.edit(settings, db, clip["id"], {"hook": "Outro gancho"})
    assert review.get(db, clip["id"])["hook"] == "Outro gancho"
    rows = json.loads(review.get(db, clip["id"])["texts_json"])["captions"]
    assert len(rows) == (engine is OneLine)
    if rows:  # Tirar a única fala não esvazia uma jogada.
        words = list(range(rows[0]["first"], rows[0]["last"] + 1))
        change = {"id": rows[0]["first"], "text": "p0 p1 p2", "cut": words}
        review.edit(settings, db, clip["id"], {"captions": [change]})
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as api:
        url = f"/api/clips/{clip['id']}"
        assert api.post(f"/api/projects/{project}/previews").status_code == 202
        worker.run_one(settings, lambda name: heard, None)
        shown = api.get(url).json()
        assert shown["status"] == "ready" and approve(api, shown).json()["status"] == "approved"
        assert api.post(f"{url}/export").status_code == 202
        worker.run_one(settings, lambda name: heard, None)
        assert api.get(url).json()["status"] == "exported"


def test_jogada_fica_com_as_pausas_e_com_o_jogo_na_tela(game, monkeypatch):
    from app.core import media

    audio = game[1].with_name("pausas.wav")
    sound = np.full(16000 * 20, 0.3)
    sound[5 * 16000 : 10 * 16000] = 0
    write_wav(audio, sound)
    args = (game[0], "x", media.probe(game[0]), audio, [], 0, 20, "center", NoCancel())
    assert len(editing.build(*args)["keep"]) == 2
    assert len(editing.build(*args, play=True)["keep"]) == 1
    # No automático, um rosto grande levaria o recorte para quem joga.
    crop = [{"from": 0, "to": 200, "mode": "crop", "path": [[0, 0.5]]}]
    monkeypatch.setattr(editing.camera.framing, "shots", lambda *_: crop)
    auto = (*args[:7], "auto", NoCancel())
    assert editing.build(*auto)["shots"] == crop
    made = editing.build(*auto, play=True)
    assert made["layout"] == "auto" and made["shots"][0]["mode"] == "blur"


def test_sem_pedir_nenhuma_imagem_sai_do_computador(settings, db, game):
    new = projects.NewProject("jogo", "file", str(game[0]), "own", "", "pt")
    projects.create(db, new, jobs.SelectOrder("opus", 2))
    ai = FakeAI()
    worker.run_one(settings, lambda name: Silent(), ai)
    assert ai.prompts == []


def test_api_guarda_o_pedido(settings, db, game):
    body = {"source": str(game[0]), "rights": {"basis": "own"}, "selection": {"plays": True}}
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as api:
        job = api.post("/api/projects", json=body).json()["job"]["id"]
    assert jobs.get(db, job)["plays"] == 1
