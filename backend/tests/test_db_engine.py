"""Connection settings canopy's locking relies on (`app.core.db`).

MariaDB 11.6.2 and later turn `innodb_snapshot_isolation` on: a locking read or update of a row
committed since the transaction's snapshot then fails (1020) instead of reading the current row,
and concurrent claims and shares answer 500. Each MariaDB connection turns it off."""


from app.core import db
from tests.conftest import TEST_DATABASE_URL, test_engine

SHOW = "SHOW VARIABLES LIKE 'innodb_snapshot_isolation'"
OFF = "SET SESSION innodb_snapshot_isolation = OFF"


class _Cursor:
    def __init__(self, row: tuple[str, str] | None) -> None:
        self.row, self.sent, self.closed = row, [], False

    def execute(self, sql: str) -> None:
        self.sent.append(sql)

    def fetchone(self) -> tuple[str, str] | None:
        return self.row

    def close(self) -> None:
        self.closed = True


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _Cursor:
        return self._cursor


def test_a_server_with_the_setting_turns_it_off() -> None:
    cursor = _Cursor(("innodb_snapshot_isolation", "ON"))
    db.read_current_rows_under_lock(_Connection(cursor))
    assert cursor.sent == [SHOW, OFF] and cursor.closed


def test_a_server_without_the_setting_is_left_alone() -> None:
    # MySQL, and MariaDB before the variable existed, would refuse the SET.
    cursor = _Cursor(None)
    db.read_current_rows_under_lock(_Connection(cursor))
    assert cursor.sent == [SHOW] and cursor.closed


def test_only_mysql_and_mariadb_engines_are_configured() -> None:
    assert db.needs_current_reads("mysql+aiomysql://u:p@h/c")
    assert db.needs_current_reads("mariadb+aiomysql://u:p@h/c")
    assert not db.needs_current_reads("postgresql+asyncpg://u:p@h/c")
    assert not db.needs_current_reads("sqlite+aiosqlite:///x.db")


def test_the_suite_engine_is_configured_as_the_apps() -> None:
    assert db.is_configured(test_engine) == db.needs_current_reads(TEST_DATABASE_URL)
