"""Portas (interfaces) que o domínio/aplicação exigem da infraestrutura (inversão de dependência)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from types import TracebackType
from typing import Protocol

from .models import Account, LedgerEntry


class AccountRepository(ABC):
    @abstractmethod
    def add(self, account: Account) -> None: ...

    @abstractmethod
    def get(self, account_id: str) -> Account | None: ...

    @abstractmethod
    def update_balance(
        self, account_id: str, expected_sequence: int, balance_cents: int, sequence: int, entry_at: datetime
    ) -> None:
        """Atualiza o saldo materializado. Falha com ConcurrencyError se a sequência mudou."""

    @abstractmethod
    def set_status(self, account_id: str, status: str) -> None: ...


class LedgerRepository(ABC):
    @abstractmethod
    def add(self, entry: LedgerEntry) -> None: ...

    @abstractmethod
    def get_by_idempotency_key(self, account_id: str, key: str) -> LedgerEntry | None: ...

    @abstractmethod
    def list_after(self, account_id: str, after_sequence: int, limit: int) -> list[LedgerEntry]: ...

    @abstractmethod
    def balance_at(self, account_id: str, at: datetime) -> tuple[int, int]:
        """Retorna (saldo, última sequência) vigentes em `at`. (0, 0) se ainda não havia lançamentos."""

    @abstractmethod
    def ledger_totals(self, account_id: str) -> tuple[int, int]:
        """Retorna (saldo recalculado somando todo o razão, quantidade de lançamentos)."""


class UnitOfWork(ABC):
    """Fronteira transacional: tudo dentro do `with` é confirmado junto ou desfeito junto."""

    accounts: AccountRepository
    entries: LedgerRepository

    @abstractmethod
    def __enter__(self) -> "UnitOfWork": ...

    @abstractmethod
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool: ...


class UnitOfWorkFactory(Protocol):
    def __call__(self, *, write: bool) -> UnitOfWork: ...
