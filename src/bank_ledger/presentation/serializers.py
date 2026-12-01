"""Conversão de entidades de domínio para JSON. Valores monetários saem como string decimal."""

from __future__ import annotations

from typing import Any

from ..domain.models import Account, BalanceSnapshot, IntegrityReport, LedgerEntry
from ..domain.money import format_cents
from ..domain.timeutil import to_iso


def account_to_json(account: Account) -> dict[str, Any]:
    return {
        "id": account.id,
        "holder_name": account.holder_name,
        "document": account.document_masked,  # CPF sempre mascarado
        "status": account.status.value,
        "balance": format_cents(account.balance_cents),
        "created_at": to_iso(account.created_at),
    }


def entry_to_json(entry: LedgerEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "account_id": entry.account_id,
        "sequence": entry.sequence,
        "type": entry.entry_type.value,
        "amount": format_cents(entry.amount_cents),
        "balance_after": format_cents(entry.balance_after_cents),
        "description": entry.description,
        "recorded_at": to_iso(entry.recorded_at),
    }


def balance_to_json(snapshot: BalanceSnapshot) -> dict[str, Any]:
    return {
        "account_id": snapshot.account_id,
        "balance": format_cents(snapshot.balance_cents),
        "currency": "BRL",
        "as_of": to_iso(snapshot.as_of),
        "last_sequence": snapshot.last_sequence,
    }


def integrity_to_json(report: IntegrityReport) -> dict[str, Any]:
    return {
        "account_id": report.account_id,
        "consistent": report.consistent,
        "stored_balance": format_cents(report.stored_balance_cents),
        "ledger_balance": format_cents(report.ledger_balance_cents),
        "stored_sequence": report.stored_sequence,
        "ledger_entries": report.ledger_entries,
    }
