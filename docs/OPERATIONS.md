# Operação

## Configuração (variáveis de ambiente)

| Variável | Obrigatória | Descrição |
|---|---|---|
| `BANK_API_KEYS` | sim* | Chaves aceitas, separadas por vírgula |
| `BANK_DOCUMENT_PEPPER` | sim* | Segredo do HMAC do CPF (≥ 16 caracteres). **Não trocar** depois de haver contas: invalida a unicidade |
| `BANK_DATABASE_PATH` | não | Caminho do SQLite (padrão `bank.db`). Use volume persistente |
| `BANK_HOST` / `BANK_PORT` | não | Padrão `127.0.0.1:8000` |
| `BANK_BUSY_TIMEOUT_MS` | não | Espera por lock antes de `503` (padrão 5000) |
| `BANK_LOG_LEVEL` | não | Padrão `INFO` |
| `BANK_ENV` | não | `development` libera chaves de exemplo (**nunca em produção**) |

\* dispensadas apenas com `BANK_ENV=development`.

## Execução

Para o desafio, `python -m bank_ledger` (servidor embutido do Flask, com threads) é suficiente.
Para produção, o servidor embutido não é recomendado: use um servidor WSGI multi-worker (por exemplo
gunicorn ou waitress) apontando para `bank_ledger.bootstrap.build_app(Settings.from_env())`, atrás de um
proxy/gateway com TLS e rate limiting. O SQLite em modo WAL suporta vários processos no **mesmo host**;
não compartilhe o arquivo via NFS nem rode várias réplicas sobre o mesmo volume de rede.
Empacotamento em container não está incluído neste repositório.

Probes: liveness `GET /health/live`, readiness `GET /health/ready`.

## Observabilidade

- Log por requisição em JSON (`request_id`, status, `duration_ms`); eventos de negócio
  (`entry_recorded`, `account_opened`, `integrity_violation`).
- Alertas sugeridos: taxa de `5xx` e `503`, latência p99, qualquer log `integrity_violation` (**severidade alta**),
  readiness falhando.

## Backup e recuperação

Banco único: use `sqlite3 bank.db ".backup backup.db"` (consistente com o sistema em execução) com
cópia para armazenamento externo e teste periódico de restauração. Após restaurar, rode
`GET /integrity` nas contas para validar.

## Runbook

| Sintoma | Ação |
|---|---|
| Aumento de `503` | Contenção de escrita. Verifique CPU/disco (fsync), reduza carga, aumente `BANK_BUSY_TIMEOUT_MS` com cautela. Clientes devem retentar com a mesma `Idempotency-Key` |
| `integrity_violation` | Pare escritas na conta afetada (`/block`), compare `ledger_entries` (fonte da verdade) com o saldo materializado, corrija o saldo a partir do razão, investigue a causa raiz |
| Cliente reclama de cobrança duplicada | Consulte o extrato; chaves idênticas nunca duplicam. Se houve duas chaves, são dois pedidos distintos; corrija com lançamento compensatório (nunca editando o razão) |
| Correção de lançamento errado | Novo lançamento de sinal oposto, com `description` referenciando o original |

## Escala (quando o SQLite não bastar)

Ver `ARCHITECTURE.md` §9: PostgreSQL com lock por linha da conta, réplicas de leitura para saldo
histórico, particionamento por conta, outbox para eventos.
