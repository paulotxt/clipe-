from pathlib import Path

from app.core.errors import ClipperError
from app.core.media import ProgressSink


class LocalFileSource:
    """Usa o vídeo onde ele está. O Clipper nunca copia, altera nem apaga o original."""

    kind = "file"

    def accepts(self, ref: str) -> bool:
        return "://" not in ref

    def validate(self, ref: str) -> str:
        # "Copiar como caminho" do Windows inclui aspas. Caminho de rede é recusado:
        # abrir \\servidor\pasta envia a credencial do Windows para esse servidor.
        text = ref.strip().strip('"').strip()
        if text.replace("/", "\\").startswith("\\\\"):
            raise ClipperError(
                "network_path",
                "Copie o vídeo para este computador. Pasta de rede não é aceita.",
                422,
            )
        path = Path(text)
        if not text or "\0" in text or not path.is_absolute():
            raise ClipperError(
                "invalid_path",
                "Informe o caminho completo do vídeo, por exemplo C:\\Videos\\entrevista.mp4. "
                "Se for um link, comece com https://.",
                422,
            )
        if path.is_dir():
            raise ClipperError("is_folder", "Isto é uma pasta. Escolha o arquivo de vídeo.", 422)
        if not path.is_file():
            raise ClipperError(
                "file_not_found",
                "Não encontrei o arquivo. Confira o caminho e se o HD está conectado.",
                422,
            )
        return str(path.resolve())

    def display_name(self, ref: str) -> str:
        return Path(ref).stem

    def acquire(self, ref: str, folder: Path, ctx: ProgressSink) -> Path:
        return Path(self.validate(ref))
