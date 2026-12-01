"""Composition root: único lugar que conhece todas as camadas e liga as dependências."""

from __future__ import annotations

import logging
import sys

from flask import Flask

from .application.services import AccountService, BalanceService, LedgerService
from .config import Settings
from .infrastructure.database import Database, make_uow_factory
from .infrastructure.security import ApiKeyAuthenticator, DocumentProtector
from .presentation.api import Services, create_app


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger("bank_ledger")
    root.handlers = [handler]
    root.setLevel(level)
    root.propagate = False


def build_app(settings: Settings) -> Flask:
    database = Database(settings.database_path, settings.busy_timeout_ms)
    database.initialize()
    uow_factory = make_uow_factory(database)
    protector = DocumentProtector(settings.document_pepper)
    services = Services(
        accounts=AccountService(uow_factory, protector.hash),
        ledger=LedgerService(uow_factory),
        balances=BalanceService(uow_factory),
        authenticator=ApiKeyAuthenticator(settings.api_keys),
        readiness=database.ping,
    )
    return create_app(services)
