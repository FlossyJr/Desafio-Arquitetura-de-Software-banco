"""Entidades do domínio. São imutáveis: toda mudança gera um novo valor."""

from __future__ import annotations

import enum
import hashlib
from dataclasses import dataclass, replace
from datetime import datetime

from .errors import AccountBlockedError, InsufficientFundsError, ValidationError
from .money import MAX_BALANCE_CENTS


class EntryType(str, enum.Enum):
    CREDIT = "CREDIT"
    DEBIT = "DEBIT"


class AccountStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class Account:
    id: str
    holder_name: str
    document_hash: str
    document_masked: str
    status: AccountStatus
    balance_cents: int
    last_sequence: int
    last_entry_at: datetime | None
    created_at: datetime

    def next_balance(self, entry_type: EntryType, amount_cents: int) -> int:
        """Regra central: valida se a conta aceita a movimentação e devolve o novo saldo."""
        if self.status is not AccountStatus.ACTIVE:
            raise AccountBlockedError("A conta está bloqueada e não aceita movimentações.")
        if entry_type is EntryType.DEBIT:
            if amount_cents > self.balance_cents:
                raise InsufficientFundsError("Saldo insuficiente para a operação.")
            return self.balance_cents - amount_cents
        new_balance = self.balance_cents + amount_cents
        if new_balance > MAX_BALANCE_CENTS:
            raise ValidationError("A operação excede o saldo máximo permitido.")
        return new_balance

    def blocked(self) -> "Account":
        return replace(self, status=AccountStatus.BLOCKED)


@dataclass(frozen=True)
class LedgerEntry:
    """Lançamento imutável do razão (ledger). Correções são feitas com novos lançamentos."""

    id: str
    account_id: str
    sequence: int
    entry_type: EntryType
    amount_cents: int
    balance_after_cents: int
    idempotency_key: str
    fingerprint: str
    description: str
    recorded_at: datetime


@dataclass(frozen=True)
class BalanceSnapshot:
    account_id: str
    balance_cents: int
    as_of: datetime
    last_sequence: int


@dataclass(frozen=True)
class IntegrityReport:
    account_id: str
    consistent: bool
    stored_balance_cents: int
    ledger_balance_cents: int
    stored_sequence: int
    ledger_entries: int


def request_fingerprint(entry_type: EntryType, amount_cents: int, description: str) -> str:
    """Identifica o conteúdo de um pedido, para detectar reuso indevido de Idempotency-Key."""
    raw = f"{entry_type.value}|{amount_cents}|{description}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
