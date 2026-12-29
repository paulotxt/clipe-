"""Configuração por variáveis de ambiente, com padrões que funcionam sem nada definido."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.core.errors import ClipperError
from app.publishing.google import Google

ROOT = Path(__file__).resolve().parents[3]
HOST = "127.0.0.1"
SCREENS = ROOT / "frontend" / "dist"  # Tela montada por `npm run build`.
GB = 1024**3


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    port: int
    whisper_model: str | None  # None: escolhe conforme o hardware
    max_download_bytes: int
    max_download_seconds: int
    ai_model: str = "opus"  # opus, sonnet ou haiku
    ai_budget_usd: float = 2.5  # Teto por análise, em equivalente de preço de API
    env_path: Path | None = None  # `.env` com a credencial do Google. None: não configurado
    google: Google = field(default_factory=Google)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "clipper.db"

    def project_dir(self, project_id: str) -> Path:
        return self.data_dir / "projects" / project_id


def _number(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError as exc:
        raise ClipperError("bad_setting", f"O ajuste {name} precisa ser um número.") from exc


def load_settings() -> Settings:
    env = os.environ
    return Settings(
        data_dir=Path(env.get("CLIPPER_DATA_DIR") or ROOT / "data").resolve(),
        port=int(_number("CLIPPER_PORT", 8000)),
        whisper_model=env.get("CLIPPER_WHISPER_MODEL") or None,
        max_download_bytes=int(_number("CLIPPER_MAX_DOWNLOAD_GB", 30) * GB),
        max_download_seconds=int(_number("CLIPPER_MAX_DOWNLOAD_MINUTES", 180) * 60),
        ai_model=env.get("CLIPPER_AI_MODEL") or "opus",
        ai_budget_usd=_number("CLIPPER_AI_BUDGET_USD", 2.5),
        env_path=ROOT / ".env",
    )
