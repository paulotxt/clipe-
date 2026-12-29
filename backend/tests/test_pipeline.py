import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import wave

import numpy as np
import pytest
from conftest import FakeEngine, ffmpeg, write_wav

from app.core import media
from app.core.errors import Cancelled, ClipperError
from app.db import jobs, projects
from app.db.database import connect
from app.transcription import transcriber
from app.worker import main as worker
from app.worker.context import JobContext
from app.worker.lock import WorkerLock


class NoCancel:
    def progress(self, fraction, message): ...
    def check_cancel(self): ...
    def milestone(self): ...


def add(db, path, **kw):
    data = {"name": "x", "source_kind": "file", "source_ref": str(path), "rights_basis": "own",
            "rights_note": "", "language": None} | kw  # fmt: skip
    return projects.create(db, projects.NewProject(**data))


def test_processa_e_reaproveita_em_outro_projeto(settings, db, video, tmp_path):
    engine = FakeEngine()
    project, job = add(db, video)
    assert worker.run_one(settings, lambda name: engine)
    assert jobs.get(db, job)["status"] == "done"
    data = json.loads(
        (settings.project_dir(project) / "transcript/transcript.json").read_text("utf-8")
    )
    assert [s["id"] for s in data["segments"]] == list(range(1, len(data["segments"]) + 1))
    assert data["language"] == "pt" and engine.blocks == 1

    copy = tmp_path / "outro nome.mp4"
    shutil.copy(video, copy)
    second, job = add(db, copy)
    worker.run_one(settings, lambda name: pytest.fail("não deveria carregar o modelo"))
    assert jobs.get(db, job)["status"] == "done"
    assert (settings.project_dir(second) / "transcript/transcript.json").is_file()
    assert not (settings.project_dir(second) / "audio").exists()


def test_transcricao_corrompida_e_refeita(settings, db, video):
    engine = FakeEngine()
    project, _ = add(db, video)
    worker.run_one(settings, lambda name: engine)
    (settings.project_dir(project) / "transcript/transcript.json").write_text("{quebrado")
    add(db, video)
    worker.run_one(settings, lambda name: engine)
    assert engine.blocks == 2


def test_queda_no_meio_retoma_do_bloco_salvo(tmp_path):
    rng = np.random.default_rng(1)
    write_wav(tmp_path / "a.wav", rng.uniform(-0.3, 0.3, 16000 * 400))
    args = (tmp_path / "a.wav", tmp_path / "parts")
    with pytest.raises(RuntimeError):
        transcriber.transcribe_file(*args, FakeEngine(fail_on_block=2), None, NoCancel())
    before = {p.name: p.stat().st_mtime_ns for p in (tmp_path / "parts").glob("0*.json")}
    assert len(before) == 2
    engine = FakeEngine()
    data = transcriber.transcribe_file(*args, engine, None, NoCancel())
    assert engine.blocks == len(transcriber.plan_blocks(wave.open(str(args[0])))) - 2
    for name, mtime in before.items():
        assert (tmp_path / "parts" / name).stat().st_mtime_ns == mtime
    starts = [w["start"] for s in data["segments"] for w in s["words"]]
    assert starts == sorted(starts) and starts[-1] > 390


def test_corte_dos_blocos_cai_no_silencio(tmp_path):
    rng = np.random.default_rng(1)
    audio = rng.uniform(-0.5, 0.5, 16000 * 300)
    audio[16000 * 110 : 16000 * 112] = 0
    write_wav(tmp_path / "a.wav", audio)
    with wave.open(str(tmp_path / "a.wav")) as wav:
        blocks = transcriber.plan_blocks(wav)
    assert 110 < blocks[0][1] / 16000 < 112
    assert blocks[0][0] == 0 and blocks[-1][1] == len(audio)
    assert all(a[1] == b[0] for a, b in zip(blocks, blocks[1:], strict=False))


def test_som_que_comeca_depois_fica_alinhado(tmp_path):
    path = tmp_path / "atrasado.mkv"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=6", "-itsoffset", "2", "-f", "lavfi",
           "-i", "sine=440:d=4", "-c:v", "libx264", "-c:a", "aac", str(path))  # fmt: skip
    media.extract_audio(path, tmp_path / "a.wav", media.probe(path), NoCancel())
    with wave.open(str(tmp_path / "a.wav")) as wav:
        audio = np.frombuffer(wav.readframes(wav.getnframes()), np.int16)
    first = np.argmax(np.abs(audio) > 500) / 16000
    assert first == pytest.approx(2, abs=0.08)


def test_canais_com_polaridade_invertida_nao_somem(tmp_path):
    path = tmp_path / "canon.mov"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=30", "-f", "lavfi", "-i",
           "sine=440:d=30", "-af", "pan=stereo|c0=c0|c1=-1*c0", "-c:v", "libx264", "-c:a",
           "pcm_s16le", str(path))  # fmt: skip
    media.extract_audio(path, tmp_path / "a.wav", media.probe(path), NoCancel())
    with wave.open(str(tmp_path / "a.wav")) as wav:
        audio = np.frombuffer(wav.readframes(wav.getnframes()), np.int16)
    assert np.abs(audio).max() > 1000


def test_arquivos_ruins_tem_mensagem_clara(tmp_path):
    silent, fake = tmp_path / "mudo.mp4", tmp_path / "falso.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=160x90:d=1", str(silent))
    fake.write_text("#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1/segredo.ts\n")
    with pytest.raises(ClipperError) as error:
        media.probe(silent)
    assert error.value.code == "no_audio"
    with pytest.raises(ClipperError) as error:
        media.probe(fake)
    assert error.value.code == "invalid_video"


def test_cancelar_encerra_o_processo(tmp_path):
    begin = time.monotonic()

    def cancel():
        if time.monotonic() - begin > 1:
            raise Cancelled

    out = tmp_path / "x.mp4"
    with pytest.raises(Cancelled):
        from app.core import process

        process.run(["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc2=d=60",
                     str(out)], check_cancel=cancel)  # fmt: skip
    assert time.monotonic() - begin < 5
    out.unlink()  # No Windows isto falharia se o FFmpeg ainda estivesse vivo.


def test_fila_recupera_cancela_e_retoma(settings, db, video):
    project, job = add(db, video)
    assert jobs.claim(db)["id"] == job
    assert jobs.claim(db) is None
    assert jobs.recover(db) == 1
    assert jobs.get(db, job)["status"] == "queued"
    assert jobs.request_cancel(db, job)["status"] == "cancelled"
    assert jobs.retry(db, job)["status"] == "queued"
    with pytest.raises(ClipperError):
        jobs.retry(db, job)
    for _ in range(jobs.MAX_INTERRUPTIONS):
        jobs.claim(db)
        jobs.recover(db)
    jobs.claim(db)
    assert jobs.recover(db) == 0
    assert jobs.get(db, job)["status"] == "failed"
    jobs.retry(db, job)
    with pytest.raises(ClipperError, match="em andamento"):
        jobs.create(db, project)


class BusyDatabase:
    """Banco ocupado nas primeiras `times` vezes em que o worker tenta encerrar a tarefa."""

    def __init__(self, monkeypatch, times):
        self.left, self.real = times, jobs.finish
        monkeypatch.setattr(jobs, "finish", self)
        monkeypatch.setattr(worker.time, "sleep", lambda _seconds: None)

    def __call__(self, *args):
        if self.left:
            self.left -= 1
            raise sqlite3.OperationalError("database is locked")
        self.real(*args)


def test_banco_ocupado_no_fim_nao_prende_a_tarefa(settings, db, video, monkeypatch):
    project, job = add(db, video)
    busy = BusyDatabase(monkeypatch, 2)
    assert worker.run_one(settings, lambda name: FakeEngine())
    assert busy.left == 0 and jobs.get(db, job)["status"] == "done"
    assert jobs.active(db, project) is None


def test_banco_ocupado_alem_do_limite_volta_para_a_fila(settings, db, video, monkeypatch):
    _, job = add(db, video)
    busy = BusyDatabase(monkeypatch, len(worker.FINISH_WAITS) + 1)
    engine = FakeEngine()
    worker.work(settings, lambda name: engine, until_idle=True)
    assert busy.left == 0 and jobs.get(db, job)["status"] == "done"
    assert engine.blocks == 1  # O que estava pronto foi aproveitado.


def test_pasta_sem_gravacao_falha_so_aquela_tarefa(settings, db, video):
    broken, job = add(db, video)
    settings.project_dir(broken).parent.mkdir(parents=True, exist_ok=True)
    settings.project_dir(broken).write_text("um arquivo no lugar da pasta")
    _, other = add(db, video)
    worker.work(settings, lambda name: FakeEngine(), until_idle=True)
    row = jobs.get(db, job)
    assert (row["status"], row["error_code"]) == ("failed", "folder_unwritable")
    assert str(settings.project_dir(broken)) in row["message"]
    assert jobs.get(db, other)["status"] == "done"


def test_logs_tem_limite(settings, db, video, tmp_path):
    handler = worker.log_file(tmp_path / "x.log")
    line = logging.LogRecord("x", logging.INFO, "", 0, "a" * 1000, None, None)
    for _ in range(7000):
        handler.handle(line)
    handler.close()
    files = {p.name: p.stat().st_size for p in tmp_path.glob("x.log*")}
    assert set(files) == {"x.log", "x.log.1"} and max(files.values()) <= 2 * 1024**2

    project, _ = add(db, video)
    log = settings.project_dir(project) / "logs" / "pipeline.log"
    log.parent.mkdir(parents=True)
    log.write_bytes(b"a" * (2 * 1024**2))
    worker.run_one(settings, lambda name: FakeEngine())
    assert log.stat().st_size < 10_000 and log.with_name("pipeline.log.1").is_file()
    log.unlink()  # No Windows isto falharia se o worker ainda segurasse o arquivo.


def test_worker_que_perde_a_trava_nao_abre_o_log(settings, monkeypatch):
    """Dois programas com o mesmo arquivo aberto impediriam a troca do log no Windows."""
    monkeypatch.setenv("CLIPPER_DATA_DIR", str(settings.data_dir))
    monkeypatch.setattr(sys, "argv", ["worker", "--until-idle"])
    lock = WorkerLock(settings.data_dir)
    assert lock.acquire()
    assert worker.main() == 0
    lock.release()
    assert not (settings.data_dir / "logs" / "worker.log").exists()


def test_dois_workers_nunca_pegam_a_mesma_tarefa(settings, db, video):
    for _ in range(20):
        add(db, video)
    taken = []

    def take():
        with connect(settings.db_path) as own:
            while row := jobs.claim(own):
                taken.append(row["id"])

    threads = [threading.Thread(target=take) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(taken) == len(set(taken)) == 20


def test_so_um_worker_por_pasta(settings):
    first, second = WorkerLock(settings.data_dir), WorkerLock(settings.data_dir)
    assert first.acquire() and not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_banco_recusa_projeto_sem_declaracao(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            """INSERT INTO projects (id, name, source_kind, source_ref, rights_basis, rights_note,
               rights_text, rights_declared_at, created_at)
               VALUES ('1','x','file','x','authorized',' ','t','2026','2026')"""
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Job Object existe só no Windows")
def test_matar_o_worker_mata_o_ffmpeg(tmp_path):
    out = tmp_path / "x.mp4"
    code = f"""
import os, subprocess, time
from app.core.process import kill_children_on_exit
kill_children_on_exit()
args = ["ffmpeg", "-y", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc2=d=60", {str(out)!r}]
subprocess.Popen(args, stdin=subprocess.DEVNULL)
print(os.getpid(), flush=True)
time.sleep(60)
"""
    fake = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    pid = fake.stdout.readline().strip()
    while not out.exists():
        time.sleep(0.1)
    with pytest.raises(PermissionError):
        out.unlink()
    subprocess.run(["taskkill", "/F", "/PID", pid], check=True, capture_output=True)
    fake.wait()
    fake.stdout.close()
    time.sleep(1)
    out.unlink()


def test_trechos_de_fala_sao_transcritos_separados(monkeypatch):
    """Um ruído no início não pode puxar a primeira palavra para longe da fala."""
    from types import SimpleNamespace as Obj

    from faster_whisper import vad

    chunks = [{"start": 0, "end": 16000}, {"start": 16000 * 27, "end": 16000 * 30}]
    monkeypatch.setattr(vad, "get_speech_timestamps", lambda audio: chunks)

    class Model:
        def transcribe(self, audio, **kw):
            assert kw["vad_filter"] is False
            if len(audio) == 16000:
                return iter([]), None
            word = Obj(word=" história", start=0.5, end=0.9, probability=0.9)
            return iter([Obj(text=" história", words=[word])]), None

    engine = transcriber.WhisperEngine.__new__(transcriber.WhisperEngine)
    engine._model = Model()
    found = list(engine.transcribe(np.zeros(16000 * 40, np.float32), "pt"))
    assert [w["start"] for s in found for w in s["words"]] == [27.5]


@pytest.mark.parametrize("name", ["cortado.mp4", "cortado.mkv"])
def test_video_incompleto_nao_vira_sucesso(tmp_path, name):
    whole, cut = tmp_path / f"inteiro-{name}", tmp_path / name
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=30", "-f", "lavfi", "-i",
           "sine=440:d=30", "-c:v", "libx264", "-c:a", "aac", "-movflags", "+faststart",
           str(whole))  # fmt: skip
    data = whole.read_bytes()
    cut.write_bytes(data[: len(data) // 2])
    media.extract_audio(whole, tmp_path / "a.wav", media.probe(whole), NoCancel())
    with pytest.raises(ClipperError) as error:
        media.extract_audio(cut, tmp_path / "b.wav", media.probe(cut), NoCancel())
    assert error.value.code in ("incomplete_video", "audio_failed")
    assert not (tmp_path / "b.wav").exists()


def test_fechar_varias_vezes_com_avanco_nao_derruba_a_tarefa(settings, db, video):
    project, job = add(db, video)
    ctx = JobContext(settings, job, project, logging.getLogger("teste"))
    for _ in range(jobs.MAX_INTERRUPTIONS + 3):
        jobs.claim(db)
        ctx.milestone()
        assert jobs.recover(db) == 1


@pytest.mark.parametrize("busy", [True, False])
def test_worker_avulso_sai_sem_erro(settings, busy):
    """Com o Clipper aberto, o comando do terminal deixa o trabalho para o worker que já existe."""
    lock = WorkerLock(settings.data_dir)
    assert not busy or lock.acquire()
    env = os.environ | {"CLIPPER_DATA_DIR": str(settings.data_dir)}
    command = [sys.executable, "-m", "app.worker", "--with-parent", "--until-idle"]
    worker = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert worker.wait(60) == 0, worker.stderr.read()
    finally:
        lock.release()
        worker.stdin.close()
