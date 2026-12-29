import socket
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from app.core.config import Settings
from app.db.database import connect, migrate


@pytest.fixture(autouse=True)
def only_this_computer(monkeypatch):
    """Nenhum teste fala com serviço de verdade, nem por engano."""
    real = socket.create_connection

    def guarded(address, *args, **kwargs):
        assert address[0] in ("127.0.0.1", "localhost", "::1"), f"saiu da máquina: {address[0]}"
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", guarded)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    config = Settings(tmp_path / "dados é", 8000, "fake", 50 * 1024**2, 60)
    migrate(config.db_path)
    return config


@pytest.fixture
def db(settings):
    with connect(settings.db_path) as connection:
        yield connection


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", *args], check=True)


@pytest.fixture(scope="session")
def video(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("vídeos com espaço") / "Entrevista São João.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=6", "-f", "lavfi", "-i",
           "sine=440:d=6", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
           "-shortest", str(path))  # fmt: skip
    return path


@pytest.fixture
def long_video(tmp_path):
    path = tmp_path / "longo.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        noise = np.random.default_rng(1).integers(-3000, 3000, 16000 * 60, dtype=np.int16)
        wav.writeframes(noise.tobytes())
    movie = tmp_path / "longo.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=5:d=60",
                    "-i", str(path), "-c:v", "libx264", "-c:a", "aac", str(movie)],
                   check=True)  # fmt: skip
    return movie


def write_wav(path: Path, samples: np.ndarray) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes((samples * 32767).astype(np.int16).tobytes())


class FakeEngine:
    """Uma palavra por segundo. Conta os blocos transcritos de verdade."""

    def __init__(self, name: str = "fake", fail_on_block: int | None = None) -> None:
        self.name = name
        self.blocks = 0
        self.fail_on_block = fail_on_block

    def detect_language(self, samples):
        return "pt"

    def transcribe(self, audio, language):
        if self.blocks == self.fail_on_block:
            raise RuntimeError("queda simulada")
        self.blocks += 1
        for second in range(int(len(audio) / 16000)):
            word = {"text": f"p{second}", "start": second, "end": second + 0.9, "probability": 1.0}
            yield {"text": word["text"], "words": [word]}
