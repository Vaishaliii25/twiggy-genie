"""Stores conversations, so they survive a restart."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from twiggy.config import settings

_saver: BaseCheckpointSaver | None = None


def saver() -> BaseCheckpointSaver:
    if _saver is None:
        raise RuntimeError("Chat storage is opened by the app's lifespan.")
    return _saver


@asynccontextmanager
async def open_chats(url: str = settings.database_url) -> AsyncIterator[None]:
    """Postgres shares the main database. SQLite gets its own file, as it allows one writer."""
    global _saver
    async with connect(url) as opened:
        await opened.setup()
        _saver = opened
        try:
            yield
        finally:
            _saver = None


@asynccontextmanager
async def connect(url: str) -> AsyncIterator[AsyncPostgresSaver | AsyncSqliteSaver]:
    scheme, _, rest = url.partition("://")
    if scheme.startswith("sqlite"):
        async with AsyncSqliteSaver.from_conn_string(rest.removeprefix("/") + ".chats.db") as chats:
            yield chats
        return
    options = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
    # asyncpg says ssl=, psycopg says sslmode=.
    url = "postgresql://" + rest.replace("?ssl=", "?sslmode=").replace("&ssl=", "&sslmode=")
    async with AsyncConnectionPool(url, max_size=10, kwargs=options, open=False) as pool:
        yield AsyncPostgresSaver(pool)
