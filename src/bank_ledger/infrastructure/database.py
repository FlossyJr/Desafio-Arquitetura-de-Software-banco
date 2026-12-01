"""Conexão SQLite, esquema e Unit of Work."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from types import TracebackType
from typing import Iterator

from ..domain.errors import TemporarilyUnavailableError
from ..domain.ports import UnitOfWork, UnitOfWorkFactory
from .repositories import SqliteAccountRepository, SqliteLedgerRepository

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id               TEXT PRIMARY KEY,
    holder_name      TEXT NOT NULL,
    document_hash    TEXT NOT NULL UNIQUE,
    document_masked  TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('ACTIVE', 'BLOCKED')),
    balance_cents    INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0),
    last_sequence    INTEGER NOT NULL DEFAULT 0,
    last_entry_at    TEXT,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    id                   TEXT PRIMARY KEY,
    account_id           TEXT NOT NULL REFERENCES accounts (id),
    sequence             INTEGER NOT NULL CHECK (sequence > 0),
    entry_type           TEXT NOT NULL CHECK (entry_type IN ('CREDIT', 'DEBIT')),
    amount_cents         INTEGER NOT NULL CHECK (amount_cents > 0),
    balance_after_cents  INTEGER NOT NULL CHECK (balance_after_cents >= 0),
    idempotency_key      TEXT NOT NULL,
    fingerprint          TEXT NOT NULL,
    description          TEXT NOT NULL,
    recorded_at          TEXT NOT NULL,
    UNIQUE (account_id, sequence),
    UNIQUE (account_id, idempotency_key)
);

-- Consulta de saldo em um instante: último lançamento com recorded_at <= T.
CREATE INDEX IF NOT EXISTS idx_entries_account_time
    ON ledger_entries (account_id, recorded_at, sequence);

-- O razão é append-only: o próprio banco impede alterações e remoções.
CREATE TRIGGER IF NOT EXISTS trg_ledger_no_update
BEFORE UPDATE ON ledger_entries
BEGIN SELECT RAISE(ABORT, 'ledger_entries is append-only'); END;

CREATE TRIGGER IF NOT EXISTS trg_ledger_no_delete
BEFORE DELETE ON ledger_entries
BEGIN SELECT RAISE(ABORT, 'ledger_entries is append-only'); END;
"""


@contextmanager
def translate_sqlite_errors() -> Iterator[None]:
    """Converte falhas transitórias do SQLite em erro de domínio retentável (HTTP 503)."""
    try:
        yield
    except sqlite3.OperationalError as exc:
        message = str(exc).lower()
        if "locked" in message or "busy" in message:
            raise TemporarilyUnavailableError("Sistema temporariamente ocupado. Tente novamente.") from exc
        raise


class Database:
    def __init__(self, path: str, busy_timeout_ms: int = 5000) -> None:
        self._path = path
        self._busy_timeout_ms = busy_timeout_ms

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=self._busy_timeout_ms / 1000, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {int(self._busy_timeout_ms)}")
        conn.execute("PRAGMA synchronous = FULL")  # durabilidade: commit só retorna após fsync
        return conn

    def initialize(self) -> None:
        conn = self.connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")  # leitores não bloqueiam o escritor
            conn.executescript(SCHEMA)
        finally:
            conn.close()

    def ping(self) -> bool:
        try:
            conn = self.connect()
        except sqlite3.Error:
            return False
        try:
            conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False
        finally:
            conn.close()


class SqliteUnitOfWork(UnitOfWork):
    def __init__(self, database: Database, write: bool) -> None:
        self._database = database
        self._write = write
        self._conn: sqlite3.Connection | None = None

    def __enter__(self) -> "SqliteUnitOfWork":
        conn = self._database.connect()
        try:
            with translate_sqlite_errors():
                # IMMEDIATE adquire o lock de escrita já no início: escritores são serializados
                # e a leitura do saldo + gravação do lançamento não sofrem condição de corrida.
                conn.execute("BEGIN IMMEDIATE" if self._write else "BEGIN")
        except BaseException:
            conn.close()
            raise
        self._conn = conn
        self.accounts = SqliteAccountRepository(conn)
        self.entries = SqliteLedgerRepository(conn)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        conn = self._conn
        if conn is None:
            return False
        try:
            if exc_type is None and self._write:
                with translate_sqlite_errors():
                    conn.execute("COMMIT")
            else:
                conn.execute("ROLLBACK")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
            self._conn = None
        return False


def make_uow_factory(database: Database) -> UnitOfWorkFactory:
    def factory(*, write: bool) -> UnitOfWork:
        return SqliteUnitOfWork(database, write)

    return factory
