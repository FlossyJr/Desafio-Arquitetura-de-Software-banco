"""Erros de domínio. A camada de apresentação os traduz para respostas HTTP."""


class DomainError(Exception):
    """Base de todos os erros de negócio esperados."""

    code = "domain_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ValidationError(DomainError):
    code = "validation_error"


class AccountNotFoundError(DomainError):
    code = "account_not_found"


class DuplicateAccountError(DomainError):
    code = "duplicate_account"


class AccountBlockedError(DomainError):
    code = "account_blocked"


class InsufficientFundsError(DomainError):
    code = "insufficient_funds"


class IdempotencyConflictError(DomainError):
    code = "idempotency_conflict"


class ConcurrencyError(DomainError):
    code = "concurrency_conflict"


class TemporarilyUnavailableError(DomainError):
    """Falha transitória de infraestrutura (ex.: banco ocupado). O cliente pode tentar de novo."""

    code = "temporarily_unavailable"
