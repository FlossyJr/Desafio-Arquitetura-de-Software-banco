"""Utilitários de teste: banco temporário, relógio controlável e composição dos serviços."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from bank_ledger.application.services import AccountService, BalanceService, LedgerService
from bank_ledger.infrastructure.database import Database, make_uow_factory
from bank_ledger.infrastructure.security import ApiKeyAuthenticator, DocumentProtector
from bank_ledger.presentation.api import Services, create_app

VALID_CPF = "529.982.247-25"
OTHER_CPF = "111.444.777-35"
API_KEY = "test-api-key-123"


class FakeClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> datetime:
        self.current += timedelta(**kwargs)
        return self.current


class BankTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.database = Database(os.path.join(self.tmp, "test.db"), busy_timeout_ms=10000)
        self.database.initialize()
        self.clock = FakeClock()
        self.uow = make_uow_factory(self.database)
        protector = DocumentProtector("pepper-for-tests-123456")
        self.accounts = AccountService(self.uow, protector.hash, self.clock)
        self.ledger = LedgerService(self.uow, self.clock)
        self.balances = BalanceService(self.uow, self.clock)
        self.services = Services(
            accounts=self.accounts,
            ledger=self.ledger,
            balances=self.balances,
            authenticator=ApiKeyAuthenticator(frozenset({API_KEY})),
            readiness=self.database.ping,
        )

    def new_account(self, cpf: str = VALID_CPF):  # type: ignore[no-untyped-def]
        return self.accounts.open_account("Maria Silva", cpf)

    def make_client(self):  # type: ignore[no-untyped-def]
        return create_app(self.services).test_client()
