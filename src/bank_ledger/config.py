"""Configuração por variáveis de ambiente (12-factor). Segredos nunca ficam no código."""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_path: str
    api_keys: frozenset[str]
    document_pepper: str
    host: str = "127.0.0.1"
    port: int = 8000
    busy_timeout_ms: int = 5000
    log_level: str = "INFO"

    @staticmethod
    def from_env() -> "Settings":
        development = os.environ.get("BANK_ENV", "production").lower() == "development"
        raw_keys = os.environ.get("BANK_API_KEYS") or ("dev-key-change-me" if development else "")
        pepper = os.environ.get("BANK_DOCUMENT_PEPPER") or ("dev-pepper-change-me" if development else "")
        keys = frozenset(k.strip() for k in raw_keys.split(",") if k.strip())
        if not keys:
            raise ConfigurationError("Defina BANK_API_KEYS (ou BANK_ENV=development para desenvolvimento local).")
        if len(pepper) < 16:
            raise ConfigurationError("Defina BANK_DOCUMENT_PEPPER com ao menos 16 caracteres.")
        return Settings(
            database_path=os.environ.get("BANK_DATABASE_PATH", "bank.db"),
            api_keys=keys,
            document_pepper=pepper,
            host=os.environ.get("BANK_HOST", "127.0.0.1"),
            port=int(os.environ.get("BANK_PORT", "8000")),
            busy_timeout_ms=int(os.environ.get("BANK_BUSY_TIMEOUT_MS", "5000")),
            log_level=os.environ.get("BANK_LOG_LEVEL", "INFO").upper(),
        )
