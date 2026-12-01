"""Casos de uso do banco: contas, lançamentos e consulta de saldo."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime
from typing import Callable

from ..domain.document import mask_cpf, normalize_cpf
from ..domain.errors import (
    AccountNotFoundError,
    IdempotencyConflictError,
    ValidationError,
)
from ..domain.models import (
    Account,
    AccountStatus,
    BalanceSnapshot,
    EntryType,
    IntegrityReport,
    LedgerEntry,
    request_fingerprint,
)
from ..domain.ports import UnitOfWork, UnitOfWorkFactory
from ..domain.timeutil import utc_now

logger = logging.getLogger("bank_ledger.application")

Clock = Callable[[], datetime]
DocumentHasher = Callable[[str], str]

_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
MAX_PAGE_SIZE = 200


class AccountService:
    def __init__(self, uow_factory: UnitOfWorkFactory, document_hasher: DocumentHasher, clock: Clock = utc_now) -> None:
        self._uow = uow_factory
        self._hash_document = document_hasher
        self._clock = clock

    def open_account(self, holder_name: str, document: str) -> Account:
        name = holder_name.strip() if isinstance(holder_name, str) else ""
        if not 2 <= len(name) <= 120 or _CONTROL_CHARS.search(name):
            raise ValidationError("'holder_name' deve ter entre 2 e 120 caracteres.")
        digits = normalize_cpf(document if isinstance(document, str) else "")
        account = Account(
            id=str(uuid.uuid4()),
            holder_name=name,
            document_hash=self._hash_document(digits),
            document_masked=mask_cpf(digits),
            status=AccountStatus.ACTIVE,
            balance_cents=0,
            last_sequence=0,
            last_entry_at=None,
            created_at=self._clock(),
        )
        with self._uow(write=True) as uow:
            uow.accounts.add(account)  # unicidade do documento garantida pelo banco
        logger.info("account_opened account_id=%s", account.id)
        return account

    def get_account(self, account_id: str) -> Account:
        with self._uow(write=False) as uow:
            return _require_account(uow, account_id)

    def block_account(self, account_id: str) -> Account:
        with self._uow(write=True) as uow:
            account = _require_account(uow, account_id)
            uow.accounts.set_status(account_id, AccountStatus.BLOCKED.value)
        logger.info("account_blocked account_id=%s", account_id)
        return account.blocked()


class LedgerService:
    """Registra créditos/débitos. É o único caminho que altera saldo."""

    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
        self._uow = uow_factory
        self._clock = clock

    def record_entry(
        self,
        account_id: str,
        entry_type: EntryType,
        amount_cents: int,
        idempotency_key: str,
        description: str = "",
    ) -> tuple[LedgerEntry, bool]:
        """Registra um lançamento. Retorna (lançamento, replayed).

        `replayed=True` indica que a mesma Idempotency-Key já havia sido processada
        e o resultado original foi devolvido sem lançar novamente.
        """
        if not isinstance(idempotency_key, str) or not _IDEMPOTENCY_KEY.match(idempotency_key):
            raise ValidationError("Header 'Idempotency-Key' é obrigatório (8-64 caracteres: letras, números, . _ : -).")
        description = (description or "").strip()
        if len(description) > 140 or _CONTROL_CHARS.search(description):
            raise ValidationError("'description' deve ter no máximo 140 caracteres.")
        fingerprint = request_fingerprint(entry_type, amount_cents, description)

        # Transação de escrita: a leitura do saldo e a gravação do lançamento são atômicas.
        with self._uow(write=True) as uow:
            account = _require_account(uow, account_id)

            existing = uow.entries.get_by_idempotency_key(account_id, idempotency_key)
            if existing is not None:
                if existing.fingerprint != fingerprint:
                    raise IdempotencyConflictError("Idempotency-Key já utilizada com um pedido diferente.")
                return existing, True

            new_balance = account.next_balance(entry_type, amount_cents)
            sequence = account.last_sequence + 1
            # recorded_at nunca regride dentro de uma conta: ordem por sequência == ordem por tempo.
            now = self._clock()
            recorded_at = max(now, account.last_entry_at) if account.last_entry_at else now
            entry = LedgerEntry(
                id=str(uuid.uuid4()),
                account_id=account_id,
                sequence=sequence,
                entry_type=entry_type,
                amount_cents=amount_cents,
                balance_after_cents=new_balance,
                idempotency_key=idempotency_key,
                fingerprint=fingerprint,
                description=description,
                recorded_at=recorded_at,
            )
            uow.entries.add(entry)
            uow.accounts.update_balance(account_id, account.last_sequence, new_balance, sequence, recorded_at)

        logger.info("entry_recorded account_id=%s seq=%s type=%s", account_id, sequence, entry_type.value)
        return entry, False

    def list_entries(self, account_id: str, after_sequence: int = 0, limit: int = 50) -> list[LedgerEntry]:
        if after_sequence < 0 or not 1 <= limit <= MAX_PAGE_SIZE:
            raise ValidationError(f"'after' deve ser >= 0 e 'limit' entre 1 e {MAX_PAGE_SIZE}.")
        with self._uow(write=False) as uow:
            _require_account(uow, account_id)
            return uow.entries.list_after(account_id, after_sequence, limit)


class BalanceService:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock = utc_now) -> None:
        self._uow = uow_factory
        self._clock = clock

    def get_balance(self, account_id: str, at: datetime | None = None) -> BalanceSnapshot:
        """Saldo atual (O(1), saldo materializado) ou em um instante passado (O(log n), via índice)."""
        with self._uow(write=False) as uow:
            account = _require_account(uow, account_id)
            if at is None:
                return BalanceSnapshot(account_id, account.balance_cents, self._clock(), account.last_sequence)
            balance, sequence = uow.entries.balance_at(account_id, at)
            return BalanceSnapshot(account_id, balance, at, sequence)

    def verify_integrity(self, account_id: str) -> IntegrityReport:
        """Reconciliação: o saldo materializado deve ser igual à soma de todo o razão."""
        with self._uow(write=False) as uow:  # leitura em snapshot único e consistente
            account = _require_account(uow, account_id)
            ledger_balance, count = uow.entries.ledger_totals(account_id)
        consistent = ledger_balance == account.balance_cents and count == account.last_sequence
        if not consistent:
            logger.error("integrity_violation account_id=%s", account_id)
        return IntegrityReport(
            account_id, consistent, account.balance_cents, ledger_balance, account.last_sequence, count
        )


def _require_account(uow: UnitOfWork, account_id: str) -> Account:
    account = uow.accounts.get(account_id)
    if account is None:
        raise AccountNotFoundError("Conta não encontrada.")
    return account
