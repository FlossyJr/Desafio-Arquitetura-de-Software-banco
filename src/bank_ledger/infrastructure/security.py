"""Proteção de dados sensíveis e autenticação."""

from __future__ import annotations

import hashlib
import hmac


class DocumentProtector:
    """Gera o hash do CPF com HMAC-SHA256 + pepper (segredo fora do banco).

    O CPF em texto puro nunca é persistido nem logado. O hash permite garantir unicidade
    sem expor o dado; o pepper impede ataque de dicionário caso o banco vaze.
    """

    def __init__(self, pepper: str) -> None:
        self._key = pepper.encode("utf-8")

    def hash(self, digits: str) -> str:
        return hmac.new(self._key, digits.encode("utf-8"), hashlib.sha256).hexdigest()


class ApiKeyAuthenticator:
    def __init__(self, api_keys: frozenset[str]) -> None:
        self._keys = [k.encode("utf-8") for k in api_keys]

    def is_valid(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        probe = candidate.encode("utf-8")
        # Percorre todas as chaves com comparação em tempo constante (evita timing attack).
        result = False
        for key in self._keys:
            result |= hmac.compare_digest(key, probe)
        return result
