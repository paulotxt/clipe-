import argparse
import sqlite3
import subprocess
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import ffmpeg
from fastapi.testclient import TestClient
from test_pipeline import NoCancel
from test_selecao import FakeAI, Speech, clip, verdict

from app import cli
from app.api.main import create_app
from app.core import media
from app.core.errors import Cancelled, ClipperError
from app.db import database, jobs, projects, selections
from app.editing import camera, framing, hints, plan, silence
from app.render import checks, exporter, frames
from app.worker import main as worker
from app.worker import pipeline

BEEPS = [1.0, 3.5, 6.0, 9.5, 12.0, 15.5, 18.0]


def flashes(path: Path, *, rate="30", delay=0.0, variable=False, size="640x360") -> Path:
    """Um clarão e um bipe de 0,3 s no mesmo instante, com silêncio entre eles."""
    on = "+".join(f"between(t,{t},{t + 0.3})" for t in BEEPS)
    video = f"color=black:s={size}:r={rate}:d=20,drawbox=color=white:t=fill:enable='{on}'"
    if variable:  # Derruba quadros de modo irregular e guarda os tempos originais.
        video += ",select='not(eq(mod(n,7),3))*not(eq(mod(n,11),5))'"
    shifted = "+".join(f"between(t,{t - delay},{t - delay + 0.3})" for t in BEEPS)
    sound = f"sine=1000:r=48000:d={20 - delay},volume=0:enable='not({shifted})'"
    ffmpeg("-f", "lavfi", "-i", video, "-itsoffset", str(delay), "-f", "lavfi", "-i", sound,
           "-c:v", "libx264", "-preset", "ultrafast", "-fps_mode", "vfr", "-c:a", "aac",
           str(path))  # fmt: skip
    return path


def starts(values: np.ndarray, rate: float) -> np.ndarray:
    on = values > values.max() / 3
    return np.flatnonzero(on & ~np.concatenate([[False], on[:-1]])) / rate


def picture_and_sound(path: Path, rate: float) -> tuple[np.ndarray, np.ndarray]:
    def read(*args):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), *args, "-"],
                              capture_output=True, check=True).stdout  # fmt: skip

    image = read("-vf", "scale=1:1:flags=area,format=gray", "-f", "rawvideo")
    sound = np.frombuffer(read("-ac", "1", "-ar", "48000", "-f", "f32le"), np.float32)
    level = np.abs(sound[: len(sound) // 48 * 48]).reshape(-1, 48).max(axis=1)
    level = np.array([level[max(i - 3, 0) : i + 1].max() for i in range(len(level))])
    return starts(np.frombuffer(image, np.uint8).astype(float), rate), starts(level, 1000)


def make(source: Path, folder: Path, start=0.5, end=19.5, quality="preview", layout="center"):
    info = media.probe(source)
    media.extract_audio(source, folder / "a.wav", info, NoCancel())
    words = [{"start": t, "end": t + 0.3} for t in BEEPS]
    made = plan.build(source, "x", info, folder / "a.wav", words, start, end, layout, NoCancel())
    exporter.render(source, info, made, quality, folder / "saída é.mp4", NoCancel())
    return made, folder / "saída é.mp4"


@pytest.mark.parametrize(
    "case",
    [{}, {"variable": True}, {"delay": 0.7}, {"rate": "24000/1001"}, {"rate": "60"}],
    ids=["30", "variavel", "som-atrasado", "23.976", "60"],
)
def test_som_e_imagem_juntos_do_inicio_ao_fim(tmp_path, case):
    made, out = make(flashes(tmp_path / "f.mkv", **case), tmp_path)
    rate = Fraction(made["fps"])
    assert len(made["keep"]) == len(BEEPS)
    picture, sound = picture_and_sound(out, float(rate))
    assert len(picture) == len(sound) == len(BEEPS)
    print("diferença em ms", round(1000 * float(np.abs(picture - sound).max()), 1))
    assert np.abs(picture - sound).max() < 1.6 / rate + 0.01
    kept = sum(b - a for a, b in made["keep"])
    info = media.probe(out)
    assert info.duration == pytest.approx(float(kept / rate), abs=0.05)
    assert (info.width, info.height) == (540, 960) and info.fps == pytest.approx(float(rate), 0.01)
    # Cada bipe continua inteiro: 7 de 0,3 s.
    assert kept / rate > len(BEEPS) * (0.3 + silence.HEAD)


def test_silencio_respeita_audio_e_transcricao(tmp_path):
    from conftest import write_wav

    rng = np.random.default_rng(1)
    audio = rng.normal(0, 0.0005, 16000 * 12)
    for a, b in ((0, 3), (5, 8), (10, 12)):
        audio[a * 16000 : b * 16000] += rng.normal(0, 0.1, (b - a) * 16000)
    write_wav(tmp_path / "a.wav", audio)
    cuts = silence.find(tmp_path / "a.wav", [], 0, 12)
    assert [(round(a, 1), round(b, 1)) for a, b in cuts] == [(3.2, 4.9), (8.2, 9.9)]
    word = [{"start": 3.0, "end": 5.0}]  # Fala baixa que a transcrição ouviu.
    assert len(silence.find(tmp_path / "a.wav", word, 0, 12)) == 1
    write_wav(tmp_path / "b.wav", audio + rng.normal(0, 0.05, len(audio)))  # Música ou jogo.
    assert silence.find(tmp_path / "b.wav", [], 0, 12) == []


def test_pedacos_curtos_e_bordas_do_plano():
    rate = Fraction(30)
    assert plan._keep([], 300, rate) == [[0, 300]]
    assert plan._keep([(1, 2), (2.1, 3)], 300, rate) == [[0, 30], [90, 300]]
    assert plan._keep([(0.0, 2)], 300, rate) == [[60, 300]]
    made = {"keep": [[0, 50], [80, 100]], "shots": [
        {"from": 0, "to": 30, "mode": "blur"},
        {"from": 30, "to": 100, "mode": "blur"}]}  # fmt: skip
    assert [(p["from"], p["to"]) for p in plan.pieces(made)] == [(0, 30), (30, 50), (80, 100)]


def test_sugere_vicios_e_repeticoes_sem_tocar_na_enfase():
    def tips(text, language="pt", gap=0.1):
        words, at = [], 0.0
        for word in text.split():
            words.append({"text": word, "start": at, "end": at + 0.3})
            at += 0.3 + gap
        found = hints.find(words, 0, len(words) - 1, language)
        return [words[i]["text"] for i in sorted(found)]

    assert tips("eu eu acho hum que a gente que a gente vai") == ["eu", "hum", "que", "a", "gente"]
    assert tips("Eu fui, ã, eu fui lá") == ["Eu", "fui,", "ã,"]
    assert tips("um dia a casa caiu e é isso") == []
    assert tips("um dia", "en") == ["um"]
    assert tips("não, não, não, muito muito bom") == []
    assert tips("eu eu acho", gap=2) == []


def test_avisa_tela_preta_silencio_e_som_baixo(tmp_path):
    path = tmp_path / "defeitos.mp4"
    picture = "testsrc2=s=108x192:r=25:d=10,drawbox=enable='between(t,3,5)':color=black:t=fill"
    sound = "sine=440:d=10,volume=enable='between(t,6,9)':volume=0"
    ffmpeg("-f", "lavfi", "-i", picture, "-f", "lavfi", "-i", sound, str(path))
    found = checks.warnings(path, 10, -14, NoCancel())
    assert [text[:9] for text in found] == ["Tela pret", "Sem som d", "O som fic"]
    assert "0:03,0" in found[0] and "0:06,0" in found[1]
    assert checks.warnings(path, 10, -30, NoCancel())[2:] == []
    ffmpeg("-f", "lavfi", "-i", "color=black:s=108x192:r=25:d=4", "-f", "lavfi", "-i",
           "anullsrc=d=4", "-shortest", str(path))  # fmt: skip
    assert len(checks.warnings(path, 4, -14, NoCancel())) == 2  # Mudo não é "baixo".


def black_warnings(tmp_path, picture: str) -> list[str]:
    path = tmp_path / "preto.mp4"
    ffmpeg("-f", "lavfi", "-i", picture, "-f", "lavfi", "-i", "sine=440:d=4", "-pix_fmt",
           "yuv420p", "-shortest", str(path))  # fmt: skip
    return [w for w in checks.warnings(path, 4, -30, NoCancel()) if w.startswith("Tela preta")]


@pytest.mark.parametrize(
    ("frames", "found"),
    [
        ("eq(n,30)", 0),
        ("between(n,30,35)", 0),  # 0,2 s
        ("between(n,30,41)", 0),  # 0,4 s
        ("gte(n,118)", 0),  # Só os últimos quadros, sem fim informado.
        ("between(n,30,44)", 1),  # 0,5 s
        ("between(n,30,89)", 1),  # 2 s
        ("gte(n,60)", 1),
    ],
)
def test_so_avisa_tela_preta_de_meio_segundo_ou_mais(tmp_path, frames, found):
    box = f"drawbox=enable='{frames}':color=black:t=fill"
    assert len(black_warnings(tmp_path, f"testsrc2=s=108x192:r=30:d=4,{box}")) == found


@pytest.mark.parametrize(("light", "found"), [(16, 1), (28, 0), (32, 0)])
def test_jogo_escuro_nao_e_tela_preta(tmp_path, light, found):
    picture = f"color=black:s=108x192:r=30:d=4,geq=lum={light}:cb=128:cr=128"
    assert len(black_warnings(tmp_path, picture)) == found


def test_pausa_e_fala_tirada_viram_um_corte_so():
    assert plan._union([(5, 6), (1, 2), (1.5, 3), (3, 4)]) == [(1, 4), (5, 6)]
    assert plan._union([(1, 5), (2, 3)]) == [(1, 5)]


def test_troca_de_cena_e_exata(tmp_path):
    path = tmp_path / "cenas.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-f", "lavfi", "-i",
           "smptebars=s=640x360:r=30:d=2", "-f", "lavfi", "-i", "sine=440:d=4",
           "-filter_complex", "[0][1]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a",
           str(path))  # fmt: skip
    made = framing.shots(path, media.probe(path), 0.5, 90, Fraction(30), NoCancel())
    assert made == [{"from": 0, "to": 90, "mode": "blur"}]  # Sem rosto: um formato só.
    changes, _ = framing._scan(path, 0.5, 90, Fraction(30), 16 / 9, NoCancel())
    assert changes == [45]


def test_nao_alterna_de_formato_quando_quase_nao_ha_rosto():
    def cut(face: int) -> list[str]:
        shots = [{"from": 0, "to": face, "mode": "crop", "path": [[0, 0.5]]},
                 {"from": face, "to": 100, "mode": "blur"}]  # fmt: skip
        return [s["mode"] for s in framing._steady(shots)]

    assert cut(40) == ["blur"] and cut(60) == ["crop", "blur"]


def samples(xs, size=0.12, every=6):
    return {i * every: [(x, size)] for i, x in enumerate(xs)}


def shot(found, crop=0.316):
    return framing._frame_shot(found, 0, max(found) + 6, crop, 30.0)


def test_camera_nao_treme_e_anda_so_quando_precisa():
    rng = np.random.default_rng(1)
    assert len(shot(samples(0.5 + rng.normal(0, 0.015, 60)))) == 1
    path = shot(samples([0.3] * 30 + [0.7] * 30))
    xs = np.array([p[1] for p in path])
    assert xs[0] == pytest.approx(0.3, abs=0.02) and xs[-1] == pytest.approx(0.7, abs=0.02)
    assert (np.diff(xs) >= 0).all() and len(path) <= 10  # Um movimento só, sem voltar.
    # Um rosto que some por instantes ou um falso rosto de um quadro não mexe a câmera.
    found = samples([0.5] * 40)
    found[60] = []
    found[90] = [(0.9, 0.12)]
    assert len(shot(found)) == 1


def test_escolhe_o_enquadramento():
    assert shot({0: [], 6: []}) is None  # Sem rosto.
    assert shot(samples([0.9] * 9, size=0.05)) is None  # Câmera de jogo no canto.
    assert shot(samples([0.5] * 9, size=0.05)) is not None
    far = {i * 6: [(0.2, 0.1), (0.8, 0.1)] for i in range(9)}
    near = {i * 6: [(0.45, 0.1), (0.6, 0.1)] for i in range(9)}
    assert shot(far) is None and len(shot(near)) == 1
    assert shot(samples([0.02] * 9))[0][1] == pytest.approx(0.158)  # Não sai do quadro.


@pytest.mark.parametrize("size", ["640x360", "360x640", "480x480", "320x1000"])
@pytest.mark.parametrize("layout", ["center", "blur", "camera"])
def test_qualquer_formato_sai_vertical(tmp_path, size, layout):
    source = flashes(tmp_path / "f.mp4", size=size)
    _, out = make(source, tmp_path, 0.5, 4, layout=layout)
    info = media.probe(out)
    assert (info.width, info.height, info.sar) == (540, 960, 1.0)


class Face:
    """Detector de mentira: um rosto sempre no mesmo lugar."""

    def __init__(self, *box):
        self.box = box

    def setInputSize(self, _size): ...  # noqa: N802

    def detect(self, _image):
        return 1, np.array([self.box], np.float32) if self.box else None


def gameplay(inset=None):
    """Jogo que muda a cada quadro, com uma câmera de fundo parado por cima."""
    rng = np.random.default_rng(1)
    room = cv2.resize(rng.integers(0, 255, (6, 8, 3), np.uint8), (160, 120))
    images = []
    for _ in range(24):
        noise = rng.integers(0, 255, (18, 32, 3), np.uint8)
        image = cv2.resize(noise, (640, 360), interpolation=cv2.INTER_NEAREST)
        image = np.roll(image, rng.integers(0, 20, 2), (0, 1))  # O cenário anda.
        if inset:
            x, y = inset
            image[y : y + 120, x : x + 160] = room
        images.append(image)
    return images


@pytest.mark.parametrize("inset", [(0, 0), (480, 240), (0, 130), (400, 30)])
def test_acha_a_camera_de_quem_joga(monkeypatch, inset):
    x, y = inset
    monkeypatch.setattr(framing, "_detector", lambda: Face(x + 60, y + 40, 40, 45))
    (a, b, c, d), face, _ = camera.find(gameplay(inset))
    assert [a * 640, b * 360, c * 640, d * 360] == pytest.approx([x, y, x + 160, y + 120], abs=5)
    assert face == pytest.approx((x + 80) / 640)


def test_acha_a_camera_em_jogo_escuro_e_quase_na_beira(monkeypatch):
    """Visto em gameplay real: contraste baixo e 6 pixels de jogo entre a câmera e a beira."""
    images = [(image * 0.06).astype(np.uint8) for image in gameplay((474, 95))]
    monkeypatch.setattr(framing, "_detector", lambda: Face(534, 135, 40, 45))
    for image in images:
        image[95:215, 474:634] += 12
    (a, b, c, d), *_ = camera.find(images)
    assert [a * 640, b * 360, c * 640, d * 360] == pytest.approx([474, 95, 634, 215], abs=2)


@pytest.mark.parametrize("inset", [True, False])
def test_automatico_divide_so_quando_ha_camera(tmp_path, monkeypatch, inset):
    source = tmp_path / "v.mp4"
    size = "160x120" if inset else "640x360"  # Sem câmera: a pessoa ocupa a imagem toda.
    ffmpeg("-f", "lavfi", "-i", "color=red:s=640x360:r=30:d=3", "-f", "lavfi", "-i",
           f"color=blue:s={size}:r=30:d=3", "-f", "lavfi", "-i", "sine=440:d=3",
           "-filter_complex", "[0][1]overlay=0:0[v]", "-map", "[v]", "-map", "2:a",
           str(source))  # fmt: skip
    face = Face(60, 40, 40, 45) if inset else Face(250, 80, 120, 140)
    monkeypatch.setattr(framing, "_detector", lambda: face)
    made = camera.automatic(source, media.probe(source), 0, 60, Fraction(30), NoCancel())
    assert [s["mode"] for s in made] == ["camera" if inset else "crop"]


def test_sem_camera_clara_nao_divide_a_tela(monkeypatch):
    monkeypatch.setattr(framing, "_detector", lambda: Face(60, 40, 40, 45))
    assert camera.find(gameplay()) is None  # Rosto dentro do jogo, sem moldura.
    monkeypatch.setattr(framing, "_detector", lambda: Face())
    assert camera.find(gameplay((0, 0))) is None


@pytest.mark.parametrize(
    "box", [(0, 0, 0.23, 0.32), (0.8, 0.7, 1, 1), (0, 0.2, 0.15, 0.6), (0.3, 0, 0.7, 0.3)]
)
def test_tela_dividida_nao_deforma_nem_sai_do_quadro(box):
    made = camera.split(box, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 16 / 9)
    a, b, c, d = made["camera"]
    assert box[0] - 1e-3 <= a < c <= box[2] + 1e-3 and box[1] - 1e-3 <= b < d <= box[3] + 1e-3
    assert (c - a) / (d - b) * 16 / 9 == pytest.approx(9 / 16 / made["panel"], rel=0.01)
    left, right = made["game"]
    assert 0 <= left < right <= 1
    assert (right - left) * 16 / 9 == pytest.approx(9 / 16 / (1 - made["panel"]), rel=0.01)


def test_jogo_com_camera_sai_com_a_camera_em_cima(tmp_path, monkeypatch):
    source = tmp_path / "jogo.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=red:s=640x360:r=30:d=4", "-f", "lavfi", "-i",
           "color=blue:s=160x120:r=30:d=4", "-f", "lavfi", "-i", "sine=440:d=4",
           "-filter_complex", "[0][1]overlay=0:0[v]", "-map", "[v]", "-map", "2:a",
           str(source))  # fmt: skip
    monkeypatch.setattr(framing, "_detector", lambda: Face(60, 40, 40, 45))
    made, out = make(source, tmp_path, 0.5, 3, layout="camera")
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1", "-pix_fmt", "rgb24",
         "-f", "rawvideo", "-"], capture_output=True, check=True).stdout  # fmt: skip
    image = np.frombuffer(raw, np.uint8).reshape(960, 540, 3).astype(int)
    seam = round(960 * made["shots"][0]["panel"])
    above, below = image[: seam - 4], image[seam + 4 :]
    assert (above[..., 2] > above[..., 0] + 100).all()  # Só a câmera, sem fio do jogo.
    assert (below[..., 0] > below[..., 2] + 100).all()  # Só o jogo, sem a câmera repetida.


def test_final_tem_volume_cor_e_tamanho_certos(tmp_path):
    _, out = make(flashes(tmp_path / "f.mp4"), tmp_path, 0.5, 8, quality="final")
    assert exporter.loudness(out, NoCancel()) == pytest.approx(-14, abs=1)
    shown = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,pix_fmt,"
         "color_space,color_range,sample_rate", "-of", "default=nw=1", str(out)],
        capture_output=True, text=True, check=True).stdout  # fmt: skip
    for item in ("h264", "width=1080", "height=1920", "yuv420p", "color_space=bt709",
                 "color_range=tv", "aac", "sample_rate=48000"):  # fmt: skip
        assert item in shown


def test_cancelar_ou_falhar_nao_deixa_arquivo(tmp_path):
    source = flashes(tmp_path / "f.mp4")
    made, out = make(source, tmp_path)
    out.unlink()
    before = set(tmp_path.iterdir())

    class Stop(NoCancel):
        calls = 0

        def check_cancel(self):
            self.calls += 1
            if self.calls > 12:
                raise Cancelled

    with pytest.raises(Cancelled):
        exporter.render(source, media.probe(source), made, "final", out, Stop())
    assert set(tmp_path.iterdir()) == before
    info = media.probe(source)
    source.write_bytes(source.read_bytes()[:4000])
    with pytest.raises(ClipperError):
        exporter.render(source, info, made, "preview", out, NoCancel())
    assert set(tmp_path.iterdir()) == before


def test_fps_de_saida():
    ntsc = [Fraction(n, 1001) for n in (24000, 30000, 60000)]
    pairs = [(23.98, ntsc[0]), (29.63, ntsc[1]), (59.94, ntsc[2]), (30.1, 30), (120, 60), (0, 30)]
    for given, wanted in pairs:
        assert frames.choose_rate(given) == wanted


def test_fila_gera_pula_o_pronto_e_cria_versao(settings, db, long_video):
    new = projects.NewProject("x", "file", str(long_video), "own", "", None)
    project, _ = projects.create(db, new, jobs.SelectOrder("opus", 2))
    ai = FakeAI(
        {"trechos": [clip(5, 80, titulo='Dor: "é/ruim"?'), clip(120, 190)]},
        {"candidatos": [verdict(1, 5, 80), verdict(2, 120, 190)]},
    )
    worker.run_one(settings, lambda name: Speech(), ai)

    def render(**order):
        job = jobs.create(db, project, jobs.RenderOrder(**{"quality": "preview"} | order))
        worker.run_one(settings, lambda name: pytest.fail("não transcreve"))
        assert jobs.get(db, job)["status"] == "done", jobs.get(db, job)["message"]
        return [c["version"] for c in selections.latest(db, project)["clips"]]

    first = render()
    files = [Path(v["preview_path"]) for v in first]
    times = [f.stat().st_mtime_ns for f in files]
    assert files[0].name.startswith("01 Dor é ruim v1 previa")
    assert [v["number"] for v in first] == [1, 1]
    render()
    assert [f.stat().st_mtime_ns for f in files] == times
    files[1].write_bytes(b"estragado")
    render()
    assert files[0].stat().st_mtime_ns == times[0] and files[1].stat().st_size > 1000
    changed = render(position=1, layout="center")
    assert [v["number"] for v in changed] == [2, 1] and files[0].exists()
    db.execute("UPDATE clips SET end_s = end_s - 5 WHERE position = 1")
    assert render(position=1)[0]["number"] == 3  # Mudou o intervalo, mudou o plano.
    assert render(quality="final", position=1)[0]["final_path"].endswith(".mp4")
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        url = f"/api/projects/{project}/render"
        assert client.post(url, json={"position": 9}).status_code == 404
        assert client.post(url, json={"layout": "dividido"}).status_code == 422
        assert client.post(url, json={}).json()["kind"] == "render"
        assert client.post(url, json={}).status_code == 409


def test_migracao_mantem_as_tarefas(tmp_path, monkeypatch):
    old = tmp_path / "sql"
    old.mkdir()
    for file in sorted(database.MIGRATIONS.glob("00[12]_*.sql")):
        (old / file.name).write_bytes(file.read_bytes())
    path = tmp_path / "c.db"
    with monkeypatch.context() as patch:
        patch.setattr(database, "MIGRATIONS", old)
        database.migrate(path)
    with database.connect(path) as db:
        db.execute("INSERT INTO projects VALUES ('p','n','file','r',NULL,'own','','t','d',NULL,"
                   "NULL,NULL,NULL,NULL,'c')")  # fmt: skip
        for name, kind in (("a", "select"), ("b", "transcribe")):
            db.execute("INSERT INTO jobs (id, project_id, status, created_at, kind) "
                       "VALUES (?, 'p', 'done', 'c', ?)", (name, kind))  # fmt: skip
        db.execute("INSERT INTO ai_calls VALUES (1, 'a', 'x', 'opus', 'ok', 0.1, 'c')")
    database.migrate(path)
    with database.connect(path) as db:
        assert [r["kind"] for r in db.execute("SELECT kind FROM jobs ORDER BY id")] == [
            "select", "transcribe"]  # fmt: skip
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE jobs SET kind = 'outro'")


def test_migracao_do_cropado_mantem_cortes_e_travas(tmp_path, monkeypatch):
    old = tmp_path / "sql"
    old.mkdir()
    for file in sorted(database.MIGRATIONS.glob("00[1-8]_*.sql")):
        (old / file.name).write_bytes(file.read_bytes())
    path = tmp_path / "c.db"
    with monkeypatch.context() as patch:
        patch.setattr(database, "MIGRATIONS", old)
        database.migrate(path)
    names = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' ORDER BY name"
    with database.connect(path) as db:
        before = [tuple(r) for r in db.execute(names)]
        db.execute("PRAGMA foreign_keys = OFF")
        columns = [r for r in db.execute("PRAGMA table_info(clips)")
                   if r["notnull"] and r["dflt_value"] is None and r["name"] != "id"]  # fmt: skip
        fields = ", ".join(["id", "layout", *(r["name"] for r in columns)])
        for n, name in enumerate(("auto", "center", "blur")):
            values = [name, name, *range(100 * n, 100 * n + len(columns))]
            db.execute(f"INSERT INTO clips ({fields}) VALUES ({', '.join('?' * len(values))})",
                       values)  # fmt: skip
    database.migrate(path)
    with database.connect(path) as db:
        assert [tuple(r) for r in db.execute(names)] == before
        assert all(r["id"] == r["layout"] and r["video_rev"] == 0
                   for r in db.execute("SELECT id, layout, video_rev FROM clips"))  # fmt: skip
        db.execute("UPDATE clips SET layout = 'zoom' WHERE id = 'blur'")
        assert db.execute("SELECT video_rev FROM clips WHERE id = 'blur'").fetchone()[0] == 1
        db.execute("UPDATE clips SET layout = 'camera' WHERE id = 'center'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE clips SET layout = 'outro'")


def test_exportar_termina_antes_o_que_ficou_pela_metade(settings, db, long_video, monkeypatch):
    new = projects.NewProject("x", "file", str(long_video), "own", "", None)
    project, _ = projects.create(db, new, jobs.SelectOrder("opus", 2))
    ai = FakeAI({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]})
    worker.run_one(settings, lambda name: Speech(), ai)
    stuck = jobs.create(db, project, jobs.RenderOrder("preview"))
    done = []

    def follow(_settings, job_id, _worker):
        done.append(job_id)
        worker.run_one(settings, lambda name: pytest.fail("não transcreve"))
        return jobs.get(db, job_id)["status"], ""

    monkeypatch.setattr(cli, "_start_worker", lambda _flag: None)
    monkeypatch.setattr(cli, "_follow", follow)
    args = argparse.Namespace(enquadramento=None, estilo=None, final=True)
    assert cli._export(settings, project, args) == 0
    assert done[0] == stuck and len(done) == 2
    version = selections.latest(db, project)["clips"][0]["version"]
    assert version["preview_path"] and version["final_path"]


def test_erros_da_exportacao_explicam(settings, db, long_video, monkeypatch):
    new = projects.NewProject("x", "file", str(long_video), "own", "", None)
    project, _ = projects.create(db, new, jobs.SelectOrder("opus", 2))
    ai = FakeAI({"trechos": [clip(5, 80)]}, {"candidatos": [verdict(1, 5, 80)]})
    worker.run_one(settings, lambda name: Speech(), ai)

    def fail() -> str:
        job = jobs.create(db, project, jobs.RenderOrder("preview"))
        worker.run_one(settings, lambda name: pytest.fail("não transcreve"))
        return jobs.get(db, job)["error_code"]

    def denied(*_args):
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(exporter, "render", denied)
        assert fail() == "output_unwritable"
    with long_video.open("ab") as file:
        file.write(b"mudou")
    assert [fail(), fail()] == ["source_changed"] * 2  # Insistir não gera corte trocado.
    long_video.unlink()
    assert fail() == "file_not_found"
    assert not list(settings.project_dir(project).glob("cortes/*.mp4"))


def test_corte_no_fim_do_video(tmp_path):
    source = flashes(tmp_path / "f.mp4")
    made, out = make(source, tmp_path, 17, 25)  # Passa do fim.
    assert made["frames"] <= 3.1 * 30 and media.probe(out).duration > 0.4
    with pytest.raises(ClipperError, match="depois do fim"):
        make(source, tmp_path, 30, 35)


def test_nome_de_arquivo():
    names = {"😀😀": "corte", 'a<b>:"/|?*c': "a b c", "..": "corte", "É só": "É só"}
    for title, wanted in names.items():
        assert pipeline._file_name(title) == wanted


def test_camera_com_muitos_movimentos_anda_sem_tranco(tmp_path):
    """Uma linha branca parada na cena: no recorte, ela mostra onde a câmera está."""
    source = tmp_path / "linha.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=black:s=1920x1080:r=30:d=20,drawbox=x=950:y=0:w=20:h=1080"
           ":color=white:t=fill", "-f", "lavfi", "-i", "sine=440:d=20", "-c:v", "libx264",
           "-preset", "ultrafast", str(source))  # fmt: skip
    path = [[n * 3, 0.5 + 0.06 * float(np.sin(n / 12))] for n in range(200)]
    made = {"version": 1, "source_sha256": "x", "start": 0, "end": 20, "fps": "30", "frames": 600,
            "keep": [[0, 600]], "layout": "auto", "loudness_lufs": -14,
            "shots": [{"from": 0, "to": 600, "mode": "crop", "path": path}]}  # fmt: skip
    out = tmp_path / "s.mp4"
    exporter.render(source, media.probe(source), made, "final", out, NoCancel())
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(out),
            "-vf",
            "crop=1080:2:0:960,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    rows = np.frombuffer(raw.stdout, np.uint8).reshape(-1, 2, 1080)[:, 0].astype(float)
    rows[rows < 60] = 0
    seen = (rows * np.arange(1080)).sum(axis=1) / rows.sum(axis=1)
    wide = 1920 * 1920 / 1080
    center = np.interp(np.arange(600), [p[0] for p in path], [p[1] for p in path])
    wanted = 960 / 1920 * wide - (center * wide - 540)
    assert np.abs(seen - wanted).max() < 1.5  # Em pixels de 1080.
    assert np.abs(np.diff(seen - wanted)).max() < 1.5
