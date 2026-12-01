# Bank Ledger

Serviço de **razão (ledger) bancário** que registra créditos e débitos em contas de clientes e informa a
**posição consolidada de saldo**, atual ou em qualquer instante do passado. Implementado em **Python**,
com **arquitetura em camadas** e foco em consistência, idempotência e segurança de dados financeiros.

> Toda a documentação está neste repositório, na pasta [`docs/`](docs/).

## Documentação

| Documento | Conteúdo |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Estrutura em camadas, modelo de dados, consistência, falhas, alta demanda, trade-offs |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Registro das decisões técnicas (ADRs) e alternativas descartadas |
| [docs/API.md](docs/API.md) | Contrato da API com exemplos |
| [docs/SECURITY.md](docs/SECURITY.md) | Proteção de dados sensíveis e ameaças consideradas |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Execução em produção, observabilidade, runbook e evolução |

## Requisitos

- Python **3.10+** (testado em 3.12)
- Nenhuma dependência além do Flask (SQLite e `unittest` vêm na biblioteca padrão)

## Como rodar localmente

```bash
# 1. Clonar e entrar na pasta
git clone <https://github.com/FlossyJr/Desafio-Arquitetura-de-Software-banco.git> bank-ledger && cd bank-ledger

# 2. Ambiente virtual e dependências
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Configuração (modo desenvolvimento usa chaves de exemplo)
export BANK_ENV=development        # Windows (PowerShell): $env:BANK_ENV="development"
export PYTHONPATH=src              # Windows (PowerShell): $env:PYTHONPATH="src"

# 4. Subir a API em http://127.0.0.1:8000
python -m bank_ledger
```

Em modo `development` a API key é `dev-key-change-me`. Fora dele, defina `BANK_API_KEYS` e
`BANK_DOCUMENT_PEPPER` (veja [`.env.example`](.env.example)); sem eles a aplicação **recusa iniciar**.

### Experimentando

```bash
H='-H X-API-Key:dev-key-change-me -H Content-Type:application/json'

# Abrir conta (CPF de teste válido)
curl $H -X POST localhost:8000/v1/accounts -d '{"holder_name":"Maria Silva","document":"529.982.247-25"}'

# Crédito de R$ 250,00 (Idempotency-Key é obrigatório)
curl $H -H "Idempotency-Key: dep-0001-abc" -X POST localhost:8000/v1/accounts/<ID>/entries -d '{"type":"CREDIT","amount":"250.00","description":"Depósito"}'

# Débito, saldo atual, saldo em um instante passado e extrato
curl $H -H "Idempotency-Key: saq-0001-abc" -X POST localhost:8000/v1/accounts/<ID>/entries -d '{"type":"DEBIT","amount":"80.25"}'
curl $H localhost:8000/v1/accounts/<ID>/balance
curl $H "localhost:8000/v1/accounts/<ID>/balance?at=2026-12-01T10:00:00Z"
curl $H localhost:8000/v1/accounts/<ID>/entries
```

## Testes

```bash
PYTHONPATH=src python -W error -m unittest discover -s tests -t . -v
```

São 45 testes (domínio, casos de uso, API e **concorrência real com threads**). O flag `-W error`
transforma qualquer warning em falha, e o código também compila limpo:

```bash
PYTHONPATH=src python -W error -m compileall -q src tests
```

## Estrutura

```
src/bank_ledger/
├── presentation/     # API HTTP (Flask): validação de entrada, auth, serialização, erros
├── application/      # Casos de uso: contas, lançamentos, saldo (definem as transações)
├── domain/           # Regras de negócio puras: entidades, dinheiro, CPF, portas (interfaces)
├── infrastructure/   # SQLite, Unit of Work, repositórios, hash de documento, API key
├── bootstrap.py      # Composition root: liga as camadas
└── config.py         # Configuração por variáveis de ambiente
tests/  docs/
```

Regra de dependência: `presentation → application → domain ← infrastructure`. O domínio não importa
nada das outras camadas; a infraestrutura implementa as interfaces (`domain/ports.py`).

## Resumo das decisões

- **Razão append-only** + saldo materializado por conta, reconciliável a qualquer momento.
- **Idempotency-Key** obrigatória em lançamentos: Os retries de rede não duplicam dinheiro.
- **Transação `BEGIN IMMEDIATE`** serializa escritas; débitos concorrentes não deixam saldo negativo.
- **Saldo em qualquer instante** em O(log n) via índice `(conta, recorded_at, sequência)`.
- **CPF** validado, armazenado só como HMAC + máscara; API protegida por chave; logs sem dados pessoais.
