import json
import re
import subprocess
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import get_args

import numpy as np
import pytest
from conftest import ffmpeg
from test_edicao import BEEPS, picture_and_sound, starts
from test_pipeline import NoCancel
from test_selecao import FakeAI, Speech, clip, verdict, written

from app.analysis import texts
from app.analysis.lines import Line
from app.core import media
from app.db import jobs, projects, selections
from app.editing import captions, framing, plan
from app.render import checks, exporter, subtitles
from app.transcription import transcriber
from app.worker import main as worker

RATE = Fraction(30)


def spoken(*items):
    return [{"text": t, "start": a, "end": b} for t, a, b in items]


def test_revisao_mantem_o_tempo_das_palavras():
    heard = spoken((" A", 1, 1.2), (" jorlano", 1.2, 1.8), (" é", 2.5, 2.6), (" bom.", 2.6, 3))
    assert captions.align("À Jornada é bom.", heard) == [
        ("À", 1, 1.2), ("Jornada", 1.2, 1.8), ("é", 2.5, 2.6), ("bom.", 2.6, 3)]  # fmt: skip
    joined = captions.align("A Jor lano é bom.", heard)
    assert [w[0] for w in joined] == ["A", "Jor", "lano", "é", "bom."]
    assert joined[1][1] == 1.2 and joined[2][2] == pytest.approx(1.8)
    added = captions.align("A jorlano não é bom.", heard)
    assert [w[0] for w in added] == ["A", "jorlano", "não", "é", "bom."]
    assert all(a[2] <= b[1] + 1e-9 for a, b in zip(added, added[1:], strict=False))
    school = spoken(("assinchala,", 0, 1), ("assinchaula", 1, 2), ("faz", 2, 3), ("prova.", 3, 4))
    fixed = captions.align("assiste aula, assiste aula, faz prova.", school)
    assert [w[0] for w in fixed][:4] == ["assiste", "aula,", "assiste", "aula,"]
    assert fixed[-1] == ("prova.", 3, 4)
    # Texto que virou outra coisa: fica o que foi ouvido.
    assert [w[0] for w in captions.align("Compre agora o meu curso", heard)][1] == "jorlano"


def test_palavra_tirada_sai_da_legenda():
    words = spoken(("eu", 0, 1), ("é", 1, 2), ("fui", 2, 3))
    line = {"first": 0, "last": 2, "text": "eu é fui", "strong": "", "cut": [1]}

    def shown(line, translated):
        made = captions.build("limpo", "", [line], translated, words, 0, 90, Fraction(30))
        return [(w[0], w[1], w[2]) for w in made["words"]]

    assert shown(line, False) == [("eu", 0, 30), ("fui", 60, 90)]
    # A tradução se espalha pelo que ficou: nenhuma palavra começa ou termina no que saiu.
    said = shown({**line, "text": "I went away"}, True)
    assert len(said) == 3 and not any(30 < x < 60 for _, a, b in said for x in (a, b))
    assert shown({**line, "cut": [0, 1, 2]}, True) == []


def test_traducao_ocupa_a_fala_e_pula_a_pausa():
    heard = spoken((" I", 1, 1.5), (" know", 1.5, 2), (" it", 4, 5))
    timed = captions.translate("Eu sei muito bem disso", heard)
    assert timed[0][1] == 1 and timed[-1][2] == 5
    assert all(b <= 2.001 or a >= 1.4 for _, a, b in timed)
    assert not any(2 < a < 4 for _, a, _ in timed)


def make_plan(
    words, style="destaque", hook="", mode="crop", strong=(), keep=None, seconds=20, start=0.0
):
    count = seconds * 30
    lines = [{"first": i, "last": i, "text": w["text"], "strong": w["text"] if i in strong else ""}
             for i, w in enumerate(words)]  # fmt: skip
    shot = {"from": 0, "to": count, "mode": mode}
    return {
        "version": plan.VERSION, "source_sha256": "x", "start": start, "end": start + seconds,
        "fps": "30", "frames": count, "keep": keep or [[0, count]], "layout": "center",
        "shots": [shot | ({"path": [[0, 0.5]]} if mode == "crop" else {})], "loudness_lufs": -14,
        "captions": captions.build(style, hook, lines, False, words, start, count, RATE),
    }  # fmt: skip


@pytest.fixture(scope="module")
def beeps(tmp_path_factory):
    path = tmp_path_factory.mktemp("bipes") / "b.mp4"
    on = "+".join(f"between(t,{t},{t + 0.3})" for t in BEEPS)
    ffmpeg("-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=20", "-f", "lavfi", "-i",
           f"sine=1000:r=48000:d=20,volume=0:enable='not({on})'", "-c:v", "libx264", "-preset",
           "ultrafast", "-c:a", "aac", str(path))  # fmt: skip
    return path


def test_legenda_junto_do_som_depois_de_tirar_pausas(beeps, tmp_path):
    words = spoken(*[("PALAVRA.", t, t + 0.3) for t in BEEPS])
    keep = [[round((t - 0.12) * 30), round((t + 1.2) * 30)] for t in BEEPS]
    made = make_plan(words, keep=keep)
    out = tmp_path / "it's uma pasta é [1], ok" / "saída.mp4"
    exporter.render(beeps, media.probe(beeps), made, "preview", out, NoCancel())
    assert [p.name for p in out.parent.iterdir()] == ["saída.mp4"]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "format=gray", "-f",
                          "rawvideo", "-"], capture_output=True, check=True).stdout  # fmt: skip
    lit = (np.frombuffer(raw, np.uint8).reshape(-1, 960 * 540) > 120).sum(axis=1).astype(float)
    shown = starts(lit, 30)
    _, heard = picture_and_sound(out, 30)
    assert len(shown) == len(heard) == len(BEEPS)
    late = shown - heard  # A palavra surge até 0,1 s antes de ser ouvida, nunca depois.
    assert late.min() > -0.13 and late.max() < 0.05


def test_legenda_nao_esconde_a_tela_preta(beeps, tmp_path):
    made = make_plan(spoken(*[("PALAVRA", i, i + 0.9) for i in range(6)]), "pulo", seconds=6)
    out = tmp_path / "preto.mp4"
    exporter.render(beeps, media.probe(beeps), made, "preview", out, NoCancel())
    assert "Tela preta de 0:00,0 a 0:06,0." in checks.warnings(out, 6, -14, NoCancel())


def screens(made, tmp_path, step=0.5):
    """Tudo o que a legenda desenha, somado, sobre fundo preto."""
    (tmp_path / "l.ass").write_text(subtitles.build(made), encoding="utf-8")
    seconds = made["frames"] / 30
    run = subprocess.run(["ffmpeg", "-v", "verbose", "-f", "lavfi", "-i",
                          f"color=0x808080:s=1080x1920:r={1 / step}:d={seconds}", "-vf",
                          "ass=l.ass,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True, cwd=tmp_path)  # fmt: skip
    log = run.stderr.decode("utf-8", "replace")
    assert (
        "ClipperTexto" in log
        and "ClipperForte" in log
        and "ClipperSerifa" in log
        and "not found" not in log
        and "failed to find" not in log
    )
    frames = np.frombuffer(run.stdout, np.uint8).reshape(-1, 1920, 1080)
    back = int(frames[-1][0, 0])
    return (frames > back + 12) | (frames < back - 12)


LONG = (
    "Institucionalização é o desenvolvimento inconstitucionalíssimo da comunicação, não é? "
    "Então WWWWWWWWWWWWWWWWWWWW ção ÇÃÕÉÊÍÚÜ ok pneumoultramicroscopicossilicovulcanoconiótico"
)


@pytest.mark.parametrize("mode", ["crop", "blur"])
@pytest.mark.parametrize("style", list(captions.STYLES))
def test_nada_sai_da_area_segura(style, mode, tmp_path):
    words = spoken(*[(w, i * 0.5, i * 0.5 + 0.5) for i, w in enumerate(LONG.split())])
    hook = "WWWWWWWWWWWWWWW inconstitucionalissimamente é ÇÃO que ninguém vê"
    made = make_plan(words, style, hook, mode, seconds=10, strong=(4, 10, 14))
    drawn = screens(made, tmp_path).any(axis=0)
    ys, xs = np.where(drawn)
    safe = captions.safe_area()
    assert xs.min() >= safe["left"] and xs.max() < 1080 - safe["right"]
    assert ys.min() >= safe["top"] and ys.max() < 1920 - safe["bottom"]
    # Gancho e legenda não se encostam: há uma faixa vazia entre os dois.
    rows = screens(make_plan(words[:6], style, hook, mode, seconds=10), tmp_path)[2].any(axis=1)
    blocks = np.flatnonzero(np.diff(np.concatenate([[0], rows.astype(int), [0]])) == 1)
    assert len(blocks) >= 2


@pytest.mark.parametrize("style", list(captions.STYLES))
def test_no_fundo_desfocado_a_legenda_fica_abaixo_da_imagem(style, tmp_path):
    words = spoken(*[(w, i * 0.5, i * 0.5 + 0.5) for i, w in enumerate(LONG.split())])
    made = make_plan(words, style, "", "blur", seconds=10, strong=(1, 4, 10, 14))
    ys = np.where(screens(made, tmp_path, 0.25).any(axis=0))[0]
    assert ys.min() >= captions.PICTURE_BOTTOM
    q = exporter.QUALITIES["final"]
    data = made["captions"]
    assert exporter._top(data, 608, q) + 608 == captions.PICTURE_BOTTOM
    assert exporter._top(data, 810, q) == 555  # 4:3 não cabe acima da legenda: fica no meio.
    old = {k: v for k, v in data.items() if k != "picture_bottom"}
    assert exporter._top(old, 608, q) == 656  # Corte já aprovado sai como foi visto.


@pytest.mark.parametrize("translated", [False, True])
@pytest.mark.parametrize("style", ["impacto", "pulo", "pilula", "marcador", "editorial"])
def test_no_auge_do_movimento_ninguem_sai_da_area_segura(style, translated, tmp_path):
    """Quadro a quadro: a palavra que passa do tamanho dura menos de 0,1 s."""
    items = ("WWWWWWWWWWWWWWWWWWWW ÇÃÕ extraordinariamente ÉÊÍ "
             "inconstitucionalissimamente jáçgq").split()  # fmt: skip
    words = spoken(*[(w, 0.1 + i * 0.4, 0.45 + i * 0.4) for i, w in enumerate(items)])
    made = make_plan(words, style, seconds=3)
    line = {"first": 0, "last": len(words) - 1, "text": " ".join(items), "strong": items[2]}
    made["captions"] = captions.build(style, "", [line], translated, words, 0, 90, RATE)
    ys, xs = np.where(screens(made, tmp_path, 1 / 30).any(axis=0))
    safe = captions.safe_area()
    assert xs.min() >= safe["left"] and xs.max() < 1080 - safe["right"]
    assert ys.min() >= safe["top"] and ys.max() < 1920 - safe["bottom"]


def test_pilula_desliza_na_mesma_linha_e_so_aparece_em_outra():
    said = [
        (w, i * 0.4, i * 0.4 + 0.35) for i, w in enumerate("isso muda tudo agora mesmo".split())
    ]
    pills = [t for *_, t in events("pilula", *said) if r"\p1" in t]
    assert [r"\move" in t for t in pills] == [False, True, True, False, True]
    # Traduzida: sem tempo exato, fica só na palavra importante. Sem ela, não há pílula.
    assert (
        sum(r"\p1" in t for *_, t in events("pilula", *said, translated=True, strong="tudo")) == 1
    )
    assert not any(r"\p1" in t for *_, t in events("pilula", *said, translated=True))


def test_movimento_continua_na_legenda_traduzida():
    said = [("isso", 0, 0.5), ("muda", 0.5, 1)]
    for style in ("impacto", "pulo", "pilula"):
        assert all(r"\fscx60" in t for *_, t in events(style, *said, translated=True))


def test_marca_texto_varre_so_a_palavra_forte():
    said = [("isso", 0, 0.5), ("muda", 0.5, 1)]
    (band,) = [t for *_, t in events("marcador", *said, strong="muda") if r"\p1" in t]
    assert band.count(r"\clip(") == 2
    assert not any(r"\p1" in t for *_, t in events("marcador", *said))


def events(style, *items, translated=False, strong=""):
    words = spoken(*items)
    line = {"first": 0, "last": len(words) - 1, "text": " ".join(w["text"] for w in words),
            "strong": strong}  # fmt: skip
    made = make_plan(words, style)
    made["captions"] = captions.build(style, "", [line], translated, words, 0, 600, RATE)
    return re.findall(r"Dialogue: (\d),0:00:([\d.]+),0:00:([\d.]+),legenda.*,,(.*)",
                      subtitles.build(made))  # fmt: skip


def test_caixa_acompanha_a_palavra_falada():
    said = (("isso", 1, 1.5), ("muda", 1.5, 2), ("tudo", 2.4, 3))
    found = events("caixa", *said)
    boxes = [(float(a), float(b)) for layer, a, b, text in found if r"\p1" in text]
    assert boxes == [(1, 1.5), (1.5, 2.3), (2.4, 3.3)]
    texts_ = [(layer, float(a)) for layer, a, _, text in found if r"\p1" not in text]
    assert texts_ == [("2", 0.9)] * 3  # A frase inteira, por cima da caixa.
    # Traduzida: sem tempo exato, a caixa fica na palavra importante.
    fixed = events("caixa", *said, translated=True, strong="muda")
    assert sum(r"\p1" in text for *_, text in fixed) == 1
    assert not any(r"\p1" in text for *_, text in events("caixa", *said, translated=True))


def test_uma_palavra_por_vez_sem_piscar():
    found = events("palavra", ("isso", 0, 0.5), ("é", 0.5, 0.6), ("de", 0.6, 0.8),
                   ("verdade", 0.8, 1.5), ("mesmo", 1.5, 2))  # fmt: skip
    shown = {}
    for _, _, end, text in found:
        shown.setdefault(end, []).append(text.split("}")[1])
    assert list(shown.values()) == [["ISSO"], ["É", "DE", "VERDADE"], ["MESMO"]]


def test_neon_tem_brilho_por_baixo_e_etiqueta_uma_faixa_por_linha():
    neon = events("neon", ("oi", 0, 1))
    assert [layer for layer, *_ in neon] == ["1", "2"] and r"\blur9" in neon[0][3]
    label = events("etiqueta", ("oi", 0, 1), ("gente", 1, 2))
    assert sum(r"\p1" in text for *_, text in label) == 1


def test_todo_estilo_tem_amostra_na_tela():
    folder = Path(__file__).parents[2] / "frontend" / "public" / "estilos"
    for kind in ("png", "webp"):
        assert {p.stem for p in folder.glob(f"*.{kind}")} == set(captions.STYLES)
    assert set(get_args(captions.Style)) == set(captions.NAMES)


def test_texto_nao_vira_comando():
    words = spoken((r"{\fs400}oi\Nfim", 0, 1))
    text = subtitles.build(make_plan(words, "limpo", r"{\pos(0,0)}ei"))
    events = text.split("[Events]")[1]
    assert "(/fs400)oi/Nfim" in events and "(/pos(0,0))ei" in events


def test_telas_curtas_sem_sobrepor():
    words = [
        {"text": w, "start": i * 0.3, "end": i * 0.3 + 0.3, "strong": False}
        for i, w in enumerate(("uma frase bem comprida que segue sem parar. " * 5).split())
    ]
    shown = subtitles.cues(words, captions.STYLES["destaque"], 672, 15)
    assert sum(len(c["words"]) for c in shown) == len(words)
    assert all(a["end"] <= b["start"] + 1e-9 for a, b in zip(shown, shown[1:], strict=False))
    assert all(c["end"] - c["start"] <= 3.5 for c in shown)


def piece(n=2):
    return texts.Piece("t", "g", [Line(i, i * 3, i * 3 + 2, i, i + 1, f"linha {i}")
                                  for i in range(1, n + 1)])  # fmt: skip


def test_resposta_dos_textos_e_conferida():
    pieces = [piece(), piece(1)]

    def check(**fields):
        data = written(texts.show(pieces, "en"), **fields)
        return texts.check(pieces, "en", data["cortes"], data["legendas"])

    good = check()
    assert [len(x["captions"]) for x in good] == [2, 1]
    assert good[0]["youtube"]["hashtags"] == ["#um", "#dois", "#três"]
    for bad in ({"gancho": ""}, {"youtube_titulo": "x" * 101}, {"gancho": "x" * 90},
                {"tiktok_legenda": "veja https://x.com"}):  # fmt: skip
        with pytest.raises(texts.Problem):
            check(**bad)
    data = written(texts.show(pieces, "en"))
    with pytest.raises(texts.Problem, match="corte 2 linha 1"):
        texts.check(pieces, "en", data["cortes"], data["legendas"][:-1])
    with pytest.raises(texts.Problem):
        texts.check(pieces, "en", data["cortes"], [*data["legendas"], data["legendas"][0]])


def test_fila_traduz_e_troca_de_estilo(settings, db, long_video, monkeypatch):
    new = projects.NewProject("x", "file", str(long_video), "own", "", "en")
    project, _ = projects.create(db, new, jobs.SelectOrder("opus", 5))

    class English(FakeAI):
        def ask(self, model, system, prompt, schema, budget_usd, check_cancel, images=()):
            answer = super().ask(model, system, prompt, schema, budget_usd, check_cancel, images)
            if schema is texts.SCHEMA:
                assert prompt.startswith("Idioma da fala: en")
                return type(answer)(written(prompt, lambda _: "frase em português"), 0.1)
            return answer

    ai = English({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]})
    worker.run_one(settings, lambda name: Speech(), ai)
    found = selections.latest(db, project)["clips"][0]
    assert found["title"] == "t" and found["texts"]["language"] == "en"

    def render(**order):
        job = jobs.create(db, project, jobs.RenderOrder(**{"quality": "preview"} | order))
        worker.run_one(settings, lambda name: pytest.fail("não transcreve"))
        assert jobs.get(db, job)["status"] == "done", jobs.get(db, job)["message"]
        return selections.latest(db, project)["clips"][0]["version"]

    first = render()
    made = first["plan"]
    assert made["captions"]["translated"] and made["captions"]["look"]["strong"] == "color"
    # O vídeo começa só com a legenda: o gancho da IA não vai para a tela.
    assert found["hook"] == found["texts"]["hook"] == made["captions"]["hook"] == ""
    assert "gancho," not in subtitles.build(made).split("[Events]")[1]
    assert {w[0] for w in made["captions"]["words"]} == {"frase", "em", "português"}
    monkeypatch.setattr(framing, "shots", lambda *a: pytest.fail("não procura rostos de novo"))
    second = render(style="destaque")
    assert second["number"] == 2 and second["plan"]["shots"] == made["shots"]
    assert render()["number"] == 2  # Sem dizer o estilo, mantém o último.
    assert render(style="sem")["plan"]["captions"] is None
    post = list(settings.project_dir(project).glob("cortes/*textos.txt"))
    assert len(post) == 1 and "TIKTOK" in post[0].read_text(encoding="utf-8")
    assert json.dumps(found["texts"])


def test_segunda_escuta_vai_para_a_ia_e_nao_se_repete(settings, db, long_video, monkeypatch):
    monkeypatch.setattr(transcriber, "is_downloaded", lambda name: True)
    new = projects.NewProject("x", "file", str(long_video), "own", "", "pt")
    project, first = projects.create(db, new, jobs.SelectOrder("opus", 5))
    engines, prompts_seen = [], []

    class Named(Speech):
        def transcribe(self, audio, language):
            engines.append(self.name)
            if self.name == "medium":
                words = [{"text": "texto bem ouvido", "start": 0.5, "end": 0.7}]
                yield {"text": "texto bem ouvido", "words": words}
            else:
                yield from super().transcribe(audio, language)

    class Spy(FakeAI):
        def ask(self, model, system, prompt, schema, budget_usd, check_cancel, images=()):
            if schema is texts.SCHEMA:
                prompts_seen.append(prompt)
            return super().ask(model, system, prompt, schema, budget_usd, check_cancel, images)

    small = replace(settings, whisper_model="small")
    for order in (None, jobs.SelectOrder("opus", 5)):
        if order:
            jobs.create(db, project, order)
        ai = Spy({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]})
        worker.run_one(small, Named, ai)
    assert engines.count("medium") == 1 and first
    assert "Segunda escuta: texto bem ouvido" in prompts_seen[0]


def test_palavras_entram_com_a_fala_e_a_forte_ganha_linha_propria():
    words = spoken(("eu", 5, 5.2), ("nunca", 5.2, 5.6), ("imaginei,", 5.6, 6.2), ("isso", 6.2, 7))
    made = make_plan(words, "cascata", "gancho", strong=(2,))
    lines = [x for x in subtitles.build(made).splitlines() if ",legenda,," in x]
    assert [x.rsplit("}", 1)[1] for x in lines] == ["eu", "nunca", "IMAGINEI", "isso"]
    begins = [float(x.split(",")[1].rsplit(":", 1)[1]) for x in lines]
    assert begins == pytest.approx([4.9, 5.1, 5.5, 6.1])
    assert len({x.split(",")[2] for x in lines}) == 1  # Somem juntas.
    size = [int(re.search(r"\\fs(\d+)", x)[1]) for x in lines]
    assert size[2] > 1.4 * size[0]
    # Com o gancho na tela não há cascata, que é alta e bateria nele.
    early = [{**w, "start": w["start"] - 4, "end": w["end"] - 4} for w in words]
    text = subtitles.build(make_plan(early, "cascata", "gancho", strong=(2,)))
    assert "IMAGINEI" not in text and "imaginei" in text


def test_sem_o_modelo_melhor_segue_e_avisa(settings, db, long_video, monkeypatch):
    monkeypatch.setattr(transcriber, "is_downloaded", lambda name: False)
    new = projects.NewProject("x", "file", str(long_video), "own", "", "pt")
    project, job = projects.create(db, new, jobs.SelectOrder("opus", 5))

    def engine(name):
        assert name == "small"
        return Speech(name)

    ai = FakeAI({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]})
    worker.run_one(replace(settings, whisper_model="small"), engine, ai)
    assert jobs.get(db, job)["status"] == "done"
    assert "sem segunda escuta" in jobs.get(db, job)["message"]


def test_gancho_desce_se_um_rosto_aparece_enquanto_ele_esta_na_tela():
    words = spoken(("oi", 6, 7))
    made = make_plan(words, "limpo", "gancho", "blur")
    assert "\\an8" in subtitles.build(made)
    made["shots"] = [{"from": 0, "to": 60, "mode": "blur"},
                     {"from": 60, "to": 600, "mode": "crop", "path": [[0, 0.5]]}]  # fmt: skip
    assert "\\an8" not in subtitles.build(made)


def test_palavra_antes_do_corte_nao_aparece():
    words = spoken(("antes", 1, 2), ("dentro", 5, 6))
    lines = [{"first": 0, "last": 1, "text": "antes dentro", "strong": ""}]
    made = captions.build("limpo", "", lines, False, words, 4.0, 300, RATE)
    assert [w[0] for w in made["words"]] == ["dentro"]


def test_palavra_esticada_sobre_a_pausa_volta_para_a_voz():
    fast = spoken(("assim", 1, 1.4), ("Aí", 1.4, 2.4), ("vai", 2.4, 2.6), ("né", 2.6, 2.7),
                  ("la", 2.7, 2.9), ("no", 2.9, 3.0))  # fmt: skip
    good = spoken(("assim", 1.1, 1.5), ("aí", 2.3, 2.45), ("vai", 2.45, 2.7), ("lá", 2.8, 3.0),
                  ("no", 3.0, 3.1))  # fmt: skip
    times = captions.retime(fast, good)
    assert times[1] == [2.3, 2.45] and times[4] == [2.8, 3.0]
    assert 2.45 <= times[3][0] <= 2.8  # Só o modelo rápido ouviu: fica entre as vizinhas.
    assert all(a[0] <= b[0] and a[1] <= b[0] + 1e-9 for a, b in zip(times, times[1:], strict=False))
    other = spoken(("nada", 1, 2), ("parecido", 2, 3))
    assert captions.retime(fast, other)[1] == [1.4, 2.4]
    lines = [{"first": 0, "last": 5, "text": "assim aí vai né lá no", "strong": "",
              "times": times}]  # fmt: skip
    made = captions.build("limpo", "", lines, False, fast, 0.0, 300, RATE)
    assert made["words"][1][1] == 69


def test_padrao_novo_nao_muda_projeto_atual(settings, db, long_video):
    from app.db import selections

    new = projects.NewProject("v", "file", str(long_video), "own", "", "pt")
    project, _ = projects.create(db, new, jobs.SelectOrder("opus", 2))
    clip = {"start": 0, "end": 20, "kind": "dica", "title": "t", "hook": "g", "reason": "r",
            "risks": "", "scores": {}, "text": "x", "texts": None}  # fmt: skip

    def choose():
        job = jobs.get(db, jobs.create(db, project, jobs.SelectOrder("opus", 2)))
        selections.save(db, job, "k", "", [], [clip])
        db.execute("UPDATE jobs SET status = 'done' WHERE project_id = ?", (project,))
        return db.execute(
            "SELECT id, style FROM clips ORDER BY rowid DESC LIMIT 1").fetchone()  # fmt: skip

    db.execute("UPDATE jobs SET status = 'done'")
    first = choose()
    assert first["style"] == captions.DEFAULT == "pulo"
    db.execute("UPDATE clips SET style = 'cascata'")  # Projeto de antes da troca.
    assert choose()["style"] == "cascata"
