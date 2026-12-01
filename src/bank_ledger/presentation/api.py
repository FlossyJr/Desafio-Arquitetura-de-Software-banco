"""API HTTP (Flask). Não contém regra de negócio: delega tudo à camada de aplicação."""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from flask import Flask, Response, g, jsonify, request
from werkzeug.exceptions import HTTPException

from ..application.services import AccountService, BalanceService, LedgerService
from ..domain.errors import (
    AccountBlockedError,
    AccountNotFoundError,
    ConcurrencyError,
    DomainError,
    DuplicateAccountError,
    IdempotencyConflictError,
    InsufficientFundsError,
    TemporarilyUnavailableError,
    ValidationError,
)
from ..domain.models import EntryType
from ..domain.money import parse_amount_to_cents
from ..domain.timeutil import parse_client_instant
from ..infrastructure.security import ApiKeyAuthenticator
from .serializers import account_to_json, balance_to_json, entry_to_json, integrity_to_json

logger = logging.getLogger("bank_ledger.http")

_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_STATUS_BY_ERROR: dict[type[DomainError], int] = {
    ValidationError: 422,
    AccountNotFoundError: 404,
    DuplicateAccountError: 409,
    IdempotencyConflictError: 409,
    ConcurrencyError: 409,
    InsufficientFundsError: 422,
    AccountBlockedError: 422,
    TemporarilyUnavailableError: 503,
}


@dataclass(frozen=True)
class Services:
    accounts: AccountService
    ledger: LedgerService
    balances: BalanceService
    authenticator: ApiKeyAuthenticator
    readiness: Callable[[], bool]


def _error(code: str, message: str, status: int) -> tuple[Response, int]:
    body = {"error": {"code": code, "message": message, "request_id": g.get("request_id")}}
    return jsonify(body), status


def _json_body() -> dict[str, Any]:
    if not request.is_json:
        raise ValidationError("Content-Type deve ser application/json.")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValidationError("Corpo da requisição deve ser um objeto JSON válido.")
    return body


def _int_param(name: str, default: int) -> int:
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValidationError(f"Parâmetro '{name}' deve ser inteiro.") from exc


def create_app(services: Services) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # limita o tamanho do corpo (proteção contra abuso)
    app.json.sort_keys = False  # type: ignore[attr-defined]

    # ---------- ciclo de vida da requisição ----------
    @app.before_request
    def _start() -> Response | tuple[Response, int] | None:
        incoming = request.headers.get("X-Request-ID", "")
        g.request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        g.started = time.perf_counter()
        if request.path.startswith("/v1/") and not services.authenticator.is_valid(request.headers.get("X-API-Key")):
            return _error("unauthorized", "API key ausente ou inválida.", 401)
        return None

    @app.after_request
    def _finish(response: Response) -> Response:
        response.headers["X-Request-ID"] = g.get("request_id", "-")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        elapsed_ms = (time.perf_counter() - g.get("started", time.perf_counter())) * 1000
        logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "request_id": g.get("request_id"),
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": round(elapsed_ms, 2),
                }
            )
        )
        return response

    # ---------- tratamento de erros ----------
    @app.errorhandler(DomainError)
    def _domain_error(exc: DomainError) -> tuple[Response, int]:
        status = _STATUS_BY_ERROR.get(type(exc), 400)
        response, code = _error(exc.code, exc.message, status)
        if isinstance(exc, TemporarilyUnavailableError):
            response.headers["Retry-After"] = "1"  # backpressure: cliente deve recuar e tentar de novo
        return response, code

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException) -> tuple[Response, int]:
        return _error("http_error", exc.description or exc.name, exc.code or 500)

    @app.errorhandler(Exception)
    def _unexpected(exc: Exception) -> tuple[Response, int]:
        logger.exception("unhandled_error request_id=%s", g.get("request_id"))
        return _error("internal_error", "Erro interno. Informe o request_id ao suporte.", 500)

    # ---------- health ----------
    @app.get("/health/live")
    def live() -> tuple[Response, int]:
        return jsonify({"status": "alive"}), 200

    @app.get("/health/ready")
    def ready() -> tuple[Response, int]:
        if services.readiness():
            return jsonify({"status": "ready"}), 200
        return jsonify({"status": "unavailable"}), 503

    # ---------- contas ----------
    @app.post("/v1/accounts")
    def open_account() -> tuple[Response, int]:
        body = _json_body()
        account = services.accounts.open_account(body.get("holder_name"), body.get("document"))  # type: ignore[arg-type]
        return jsonify(account_to_json(account)), 201

    @app.get("/v1/accounts/<account_id>")
    def get_account(account_id: str) -> tuple[Response, int]:
        return jsonify(account_to_json(services.accounts.get_account(account_id))), 200

    @app.post("/v1/accounts/<account_id>/block")
    def block_account(account_id: str) -> tuple[Response, int]:
        return jsonify(account_to_json(services.accounts.block_account(account_id))), 200

    # ---------- lançamentos ----------
    @app.post("/v1/accounts/<account_id>/entries")
    def record_entry(account_id: str) -> tuple[Response, int]:
        body = _json_body()
        try:
            entry_type = EntryType(str(body.get("type", "")).upper())
        except ValueError as exc:
            raise ValidationError("'type' deve ser CREDIT ou DEBIT.") from exc
        amount_cents = parse_amount_to_cents(body.get("amount"))
        description = body.get("description", "")
        if not isinstance(description, str):
            raise ValidationError("'description' deve ser texto.")
        entry, replayed = services.ledger.record_entry(
            account_id,
            entry_type,
            amount_cents,
            request.headers.get("Idempotency-Key", ""),
            description,
        )
        response = jsonify(entry_to_json(entry))
        if replayed:
            response.headers["Idempotent-Replayed"] = "true"
        return response, 200 if replayed else 201

    @app.get("/v1/accounts/<account_id>/entries")
    def list_entries(account_id: str) -> tuple[Response, int]:
        limit = _int_param("limit", 50)
        entries = services.ledger.list_entries(account_id, _int_param("after", 0), limit)
        next_after = entries[-1].sequence if len(entries) == limit else None
        return jsonify({"items": [entry_to_json(e) for e in entries], "next_after": next_after}), 200

    # ---------- saldo ----------
    @app.get("/v1/accounts/<account_id>/balance")
    def get_balance(account_id: str) -> tuple[Response, int]:
        raw_at = request.args.get("at")
        at = parse_client_instant(raw_at) if raw_at else None
        return jsonify(balance_to_json(services.balances.get_balance(account_id, at))), 200

    @app.get("/v1/accounts/<account_id>/integrity")
    def integrity(account_id: str) -> tuple[Response, int]:
        return jsonify(integrity_to_json(services.balances.verify_integrity(account_id))), 200

    return app
