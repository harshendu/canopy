from collections.abc import AsyncGenerator
from typing import Any, TypeVar

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings


def needs_current_reads(url: str) -> bool:
    """Whether `url` may name a MariaDB server (`read_current_rows_under_lock`)."""
    return make_url(url).get_backend_name() in ("mysql", "mariadb")


def read_current_rows_under_lock(dbapi_connection: Any, _record: Any = None) -> None:
    """MariaDB 11.6.2 and later turn `innodb_snapshot_isolation` on: a locking read or update of
    a row committed since the transaction's snapshot then fails (1020), where MySQL and earlier
    MariaDB read the current row. canopy's claim and share locks read the current row, so each
    connection to a server that has the setting turns it off."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SHOW VARIABLES LIKE 'innodb_snapshot_isolation'")
        if cursor.fetchone():
            cursor.execute("SET SESSION innodb_snapshot_isolation = OFF")
    finally:
        cursor.close()


def configure(engine: AsyncEngine) -> AsyncEngine:
    """Give every connection of `engine` the settings canopy's locking relies on."""
    if needs_current_reads(engine.url.render_as_string(hide_password=False)):
        event.listen(engine.sync_engine, "connect", read_current_rows_under_lock)
    return engine


def is_configured(engine: AsyncEngine) -> bool:
    return event.contains(engine.sync_engine, "connect", read_current_rows_under_lock)


engine = configure(create_async_engine(settings.DATABASE_URL, echo=False, pool_pre_ping=True))

async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


ID_MAX = 2**31 - 1  # the largest id an integer column holds on every database
_Row = TypeVar("_Row")


async def get_named(session: AsyncSession, model: type[_Row], row_id: int) -> _Row | None:
    """`session.get` for an id a caller sent: one no id column can hold names nothing
    (PostgreSQL's driver, and SQLite's past 64 bits, raise instead of finding none)."""
    if not 0 < row_id <= ID_MAX:
        return None
    return await session.get(model, row_id)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
