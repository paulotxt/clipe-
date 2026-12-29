"""Clipper completo com transcrição e IA simuladas, em pasta temporária, para testar a tela."""

import json
import shutil
import sys
import threading
import time
from pathlib import Path

import uvicorn
from conftest import ffmpeg
from fake_google import CLIENT, FakeGoogle
from test_selecao import FakeAI, Speech, clip, verdict

from app.analysis.provider import Check, ClaudeCode
from app.api import care, publish
from app.api.main import create_app
from app.core.config import Settings
from app.db.database import connect, migrate
from app.publishing import sender
from app.worker import main as worker


def attend(settings: Settings) -> None:
    ai = FakeAI(
        {
            "trechos": [
                clip(
                    5,
                    80,
                    riscos="O nome da pessoa dito aos 12 s pode ter sido ouvido errado, e o "
                    "número de alunos citado depois precisa ser conferido antes de postar.",
                ),
                clip(120, 200, titulo="Segundo corte"),
            ]
        },
        {"candidatos": [verdict(1, 5, 80), verdict(2, 120, 200)]},
    )
    while True:
        with connect(settings.db_path) as db:
            db.execute("INSERT OR REPLACE INTO worker_status VALUES (1, 1, ?)", (time.time(),))
        if not (worker.run_one(settings, lambda _name: Speech(), ai) or sender.run_once(settings)):
            time.sleep(0.3)


if __name__ == "__main__":
    port, folder = int(sys.argv[1]), Path(sys.argv[2])
    shutil.rmtree(folder, ignore_errors=True)
    google = FakeGoogle()
    config = Settings(
        folder / "dados é", port, "fake", 1, 1, env_path=folder / ".env", google=google.urls
    )
    migrate(config.db_path)
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=60", "-f", "lavfi", "-i",
           "anoisesrc=d=60:r=16000:a=0.1", "-c:v", "libx264", "-preset", "ultrafast",
           "-c:a", "aac", str(folder / "entrevista.mp4"))  # fmt: skip
    credential = folder / "client_secret.json"
    credential.write_text(json.dumps(CLIENT), encoding="utf-8")
    publish.pick = lambda _kind: str(credential)  # No lugar da janela do Windows.
    care.pick = lambda _kind: str(folder)
    ClaudeCode.check = lambda _self: Check("ok", "Conectado, plano Max.", "9.9.9")
    threading.Thread(target=attend, args=(config,), daemon=True).start()
    uvicorn.run(create_app(config), host="127.0.0.1", port=port, log_level="warning")
