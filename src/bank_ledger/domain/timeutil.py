"""Utilitários de tempo. Todo instante do sistema é UTC, com timezone explícito."""

from __future__ import annotations

from datetime import datetime, timezone

from .errors import ValidationError

_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(value: datetime) -> str:
    """Formato de largura fixa: a ordem lexicográfica equivale à ordem cronológica."""
    return value.astimezone(timezone.utc).strftime(_FORMAT)


def from_iso(value: str) -> datetime:
    return datetime.strptime(value, _FORMAT).replace(tzinfo=timezone.utc)


def parse_client_instant(raw: str) -> datetime:
    """Interpreta um instante ISO 8601 enviado pelo cliente. Exige timezone explícito."""
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValidationError("Parâmetro 'at' deve estar em ISO 8601, ex.: 2026-12-01T10:00:00Z.") from exc
    if parsed.tzinfo is None:
        raise ValidationError("Parâmetro 'at' deve informar timezone (ex.: 'Z' ou '-03:00').")
    return parsed.astimezone(timezone.utc)
