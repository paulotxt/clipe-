from pathlib import Path
from typing import Protocol

from app.core.media import ProgressSink


class SourceAdapter(Protocol):
    """Uma origem de vídeo. Para criar outra, implemente isto e inclua em `app.sources.adapters`."""

    kind: str

    def accepts(self, ref: str) -> bool: ...

    def validate(self, ref: str) -> str:
        """Checagem rápida ao criar o projeto. Devolve a referência normalizada ou lança erro."""

    def display_name(self, ref: str) -> str: ...

    def acquire(self, ref: str, folder: Path, ctx: ProgressSink) -> Path:
        """Entrega o arquivo local. Pode demorar; roda no worker."""
