# API

Base: `http://localhost:8000`. JSON em UTF-8. Todas as rotas `/v1/*` exigem o header `X-API-Key`.
Valores monetários trafegam como **string decimal** com 2 casas (`"150.75"`), moeda BRL.

Erros seguem sempre o formato:
```json
{"error": {"code": "insufficient_funds", "message": "Saldo insuficiente para a operação.", "request_id": "..."}}
```
Envie `X-Request-ID` (opcional) para correlação; ele é devolvido na resposta.

## Contas

### `POST /v1/accounts`
```json
{"holder_name": "Maria Silva", "document": "529.982.247-25"}
```
`201` → `{"id","holder_name","document":"***.982.247-**","status":"ACTIVE","balance":"0.00","created_at"}`.
Erros: `422 validation_error` (nome/CPF inválido), `409 duplicate_account`.

### `GET /v1/accounts/{id}` → `200` conta | `404 account_not_found`
### `POST /v1/accounts/{id}/block` → `200` conta bloqueada (não aceita mais lançamentos)

## Lançamentos

### `POST /v1/accounts/{id}/entries`
Headers: `Idempotency-Key: <8-64 chars [A-Za-z0-9._:-]>` (**obrigatório**).
```json
{"type": "CREDIT", "amount": "150.75", "description": "Depósito"}
```
| Status | Significado |
|---|---|
| `201` | Lançamento criado |
| `200` + `Idempotent-Replayed: true` | Chave já processada; devolve o original |
| `409 idempotency_conflict` | Chave reutilizada com conteúdo diferente |
| `422 insufficient_funds` / `account_blocked` / `validation_error` | Regra de negócio / entrada inválida |
| `503 temporarily_unavailable` (+`Retry-After`) | Contenção; tente novamente com a **mesma** chave |

Resposta: `{"id","account_id","sequence","type","amount","balance_after","description","recorded_at"}`.

### `GET /v1/accounts/{id}/entries?after=0&limit=50`
Extrato paginado por cursor. `{"items":[...], "next_after": <sequence>|null}`; use `next_after` como
`after` na próxima chamada. `limit` máximo 200.

## Saldo

### `GET /v1/accounts/{id}/balance`
Saldo atual: `{"account_id","balance":"169.75","currency":"BRL","as_of","last_sequence"}`.

### `GET /v1/accounts/{id}/balance?at=2026-12-01T10:00:00-03:00`
Saldo vigente no instante `at` (ISO 8601 **com timezone**; limite inclusivo). Antes do primeiro
lançamento retorna `0.00`.

### `GET /v1/accounts/{id}/integrity`
Reconcilia o saldo materializado com a soma do razão:
`{"consistent": true, "stored_balance", "ledger_balance", "stored_sequence", "ledger_entries"}`.

## Saúde (sem autenticação)
- `GET /health/live`: processo vivo.
- `GET /health/ready`: `200` se o banco responde, senão `503`.
