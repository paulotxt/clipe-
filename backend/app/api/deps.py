import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.db.database import connect


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


Config = Annotated[Settings, Depends(_settings)]


def _database(config: Config) -> Iterator[sqlite3.Connection]:
    with connect(config.db_path) as db:
        yield db


Db = Annotated[sqlite3.Connection, Depends(_database, scope="function")]
