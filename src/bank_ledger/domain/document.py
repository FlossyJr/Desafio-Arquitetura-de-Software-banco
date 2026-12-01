"""Validação de CPF (11 dígitos com dígitos verificadores)."""

from __future__ import annotations

import re

from .errors import ValidationError


def normalize_cpf(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if not _is_valid_cpf(digits):
        raise ValidationError("'document' deve ser um CPF válido.")
    return digits


def mask_cpf(digits: str) -> str:
    """Exibição segura: ***.456.789-** (nunca o CPF completo)."""
    return f"***.{digits[3:6]}.{digits[6:9]}-**"


def _check_digit(base: str) -> int:
    weight = len(base) + 1
    total = sum(int(d) * (weight - i) for i, d in enumerate(base))
    remainder = (total * 10) % 11
    return 0 if remainder == 10 else remainder


def _is_valid_cpf(digits: str) -> bool:
    if len(digits) != 11 or digits == digits[0] * 11:
        return False
    return _check_digit(digits[:9]) == int(digits[9]) and _check_digit(digits[:10]) == int(digits[10])
