"""Implementações SQLite dos repositórios definidos em domain/ports.py."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ..domain.errors import ConcurrencyError, DuplicateAccountError
from ..domain.models import Account, AccountStatus, EntryType, LedgerEntry
from ..domain.ports import AccountRepository, LedgerRepository
from ..domain.timeutil import from_iso, to_iso


def _account_from_row(row: sqlite3.Row) -> Account:
    return Account(
        id=row["id"],
        holder_name=row["holder_name"],
        document_hash=row["document_hash"],
        document_masked=row["document_masked"],
        status=AccountStatus(row["status"]),
        balance_cents=row["balance_cents"],
        last_sequence=row["last_sequence"],
        last_entry_at=from_iso(row["last_entry_at"]) if row["last_entry_at"] else None,
        created_at=from_iso(row["created_at"]),
    )


def _entry_from_row(row: sqlite3.Row) -> LedgerEntry:
    return LedgerEntry(
        id=row["id"],
        account_id=row["account_id"],
        sequence=row["sequence"],
        entry_type=EntryType(row["entry_type"]),
        amount_cents=row["amount_cents"],
        balance_after_cents=row["balance_after_cents"],
        idempotency_key=row["idempotency_key"],
        fingerprint=row["fingerprint"],
        description=row["description"],
        recorded_at=from_iso(row["recorded_at"]),
    )


class SqliteAccountRepository(AccountRepository):
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, account: Account) -> None:
        try:
            self._conn.execute(
                "INSERT INTO accounts (id, holder_name, document_hash, document_masked, status,"
                " balance_cents, last_sequence, last_entry_at, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    account.id,
                    account.holder_name,
                    account.document_hash,
                    account.document_masked,
                    account.status.value,
                    account.balance_cents,
                    account.last_sequence,
                    None,
                    to_iso(account.created_at),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateAccountError("Já existe uma conta para este documento.") from exc

    def get(self, account_id: str) -> Account | None:
        row = self._conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return _account_from_row(row) if row else None

    def update_balance(
        self, account_id: str, expected_sequence: int, balance_cents: int, sequence: int, entry_at: datetime
    ) -> None:
        # Defesa em profundidade (controle otimista): só atualiza se ninguém avançou a sequência.
        cursor = self._conn.execute(
            "UPDATE accounts SET balance_cents = ?, last_sequence = ?, last_entry_at = ?"
            " WHERE id = ? AND last_sequence = ?",
            (balance_cents, sequence, to_iso(entry_at), account_id, expected_sequence),
        )
        if cursor.rowcount != 1:
            raise ConcurrencyError("A conta foi modificada por outra operação. Tente novamente.")

    def set_status(self, account_id: str, status: str) -> None:
        self._conn.execute("UPDATE accounts SET status = ? WHERE id = ?", (status, account_id))


class SqliteLedgerRepository(LedgerRepository):
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, entry: LedgerEntry) -> None:
        self._conn.execute(
            "INSERT INTO ledger_entries (id, account_id, sequence, entry_type, amount_cents,"
            " balance_after_cents, idempotency_key, fingerprint, description, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                entry.id,
                entry.account_id,
                entry.sequence,
                entry.entry_type.value,
                entry.amount_cents,
                entry.balance_after_cents,
                entry.idempotency_key,
                entry.fingerprint,
                entry.description,
                to_iso(entry.recorded_at),
            ),
        )

    def get_by_idempotency_key(self, account_id: str, key: str) -> LedgerEntry | None:
        row = self._conn.execute(
            "SELECT * FROM ledger_entries WHERE account_id = ? AND idempotency_key = ?", (account_id, key)
        ).fetchone()
        return _entry_from_row(row) if row else None

    def list_after(self, account_id: str, after_sequence: int, limit: int) -> list[LedgerEntry]:
        rows = self._conn.execute(
            "SELECT * FROM ledger_entries WHERE account_id = ? AND sequence > ? ORDER BY sequence LIMIT ?",
            (account_id, after_sequence, limit),
        ).fetchall()
        return [_entry_from_row(r) for r in rows]

    def balance_at(self, account_id: str, at: datetime) -> tuple[int, int]:
        row = self._conn.execute(
            "SELECT balance_after_cents, sequence FROM ledger_entries"
            " WHERE account_id = ? AND recorded_at <= ? ORDER BY recorded_at DESC, sequence DESC LIMIT 1",
            (account_id, to_iso(at)),
        ).fetchone()
        return (row["balance_after_cents"], row["sequence"]) if row else (0, 0)

    def ledger_totals(self, account_id: str) -> tuple[int, int]:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(CASE entry_type WHEN 'CREDIT' THEN amount_cents ELSE -amount_cents END), 0) AS total,"
            " COUNT(*) AS n FROM ledger_entries WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        return int(row["total"]), int(row["n"])
