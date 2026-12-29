from app.core.config import Settings
from app.sources.base import SourceAdapter
from app.sources.direct_url import DirectUrlSource
from app.sources.local_file import LocalFileSource


def adapters(settings: Settings) -> list[SourceAdapter]:
    return [
        DirectUrlSource(settings.max_download_bytes, settings.max_download_seconds),
        LocalFileSource(),
    ]


def resolve(settings: Settings, ref: str) -> tuple[SourceAdapter, str]:
    """Escolhe a origem e devolve a referência já conferida."""
    text = ref.strip().strip('"').strip()
    sites = ("www.", "m.youtube.com/", "youtube.com/", "youtu.be/", "drive.google.com/")
    if text.lower().startswith((*sites, "dropbox.com/")):
        text = "https://" + text  # Link copiado sem o começo.
    adapter = next(a for a in adapters(settings) if a.accepts(text))
    return adapter, adapter.validate(text)
