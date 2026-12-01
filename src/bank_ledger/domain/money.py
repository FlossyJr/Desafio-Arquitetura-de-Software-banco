"""Dinheiro é sempre inteiro em centavos: float jamais é usado em cálculo financeiro."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from .errors import ValidationError

MAX_AMOUNT_CENTS = 100_000_000_00  # R$ 100 milhões por movimentação
MAX_BALANCE_CENTS = 10**15  # teto de saldo, bem abaixo do limite de inteiro de 64 bits


def parse_amount_to_cents(value: Any) -> int:
    """Converte '10.50' (ou número JSON) em 1050. Rejeita valores inválidos e > 2 casas decimais."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValidationError("'amount' deve ser um número ou string decimal, ex.: \"10.50\".")
    try:
        amount = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValidationError("'amount' não é um número válido.") from exc
    if not amount.is_finite():
        raise ValidationError("'amount' não é um número válido.")
    if amount <= 0:
        raise ValidationError("'amount' deve ser maior que zero.")
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValidationError("'amount' aceita no máximo 2 casas decimais.")
    result = int(cents)
    if result > MAX_AMOUNT_CENTS:
        raise ValidationError("'amount' excede o limite por movimentação.")
    return result


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    absolute = abs(cents)
    return f"{sign}{absolute // 100}.{absolute % 100:02d}"
