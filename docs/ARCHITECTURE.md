# Arquitetura

## 1. Problema e requisitos

O banco precisa (a) **registrar** créditos e débitos, (b) **consultar o saldo** de um cliente em um
instante qualquer e (c) **continuar confiável** sob instabilidade, alta demanda e falhas parciais.
Em dados financeiros, inconsistência tem impacto direto no cliente, então a prioridade é:

> **Correção e durabilidade > disponibilidade de escrita > latência.**

Premissas:

- Moeda única (BRL). Um CPF = uma conta (simplificação; ver ADR-009).
- Não há saldo negativo / cheque especial: débito sem saldo é recusado.
- O instante de um lançamento é definido **pelo servidor**, não pelo cliente (sem retroatividade).
  Correção de erros é feita com um novo lançamento compensatório, nunca editando o passado.
- Transferências entre contas e integrações (PIX, boleto) estão fora de escopo; o desenho comporta
  ambos (ver seção 9).

## 2. Visão em camadas

```
 Cliente HTTP
      │
┌─────▼────────────────────────────────────────────┐
│ PRESENTATION  (Flask)                            │  valida entrada, autentica, traduz
│  api.py · serializers.py                         │  erros de domínio → HTTP
└─────┬────────────────────────────────────────────┘
┌─────▼────────────────────────────────────────────┐
│ APPLICATION   (casos de uso)                     │  define a transação (Unit of Work),
│  AccountService · LedgerService · BalanceService │  idempotência, orquestração
└─────┬────────────────────────────────────────────┘
┌─────▼────────────────────────────────────────────┐
│ DOMAIN        (Python puro)                      │  regras: saldo, bloqueio, dinheiro,
│  models · money · document · errors · ports      │  CPF. Define as interfaces (ports)
└─────▲────────────────────────────────────────────┘
┌─────┴────────────────────────────────────────────┐
│ INFRASTRUCTURE                                   │  SQLite, Unit of Work, repositórios,
│  database · repositories · security              │  HMAC do CPF, API keys
└──────────────────────────────────────────────────┘
```

**Regra de dependência:** cada camada só conhece a de baixo; a infraestrutura *implementa* as portas do
domínio (inversão de dependência). Consequências práticas:

| Camada | Responsabilidade | Não deve |
|---|---|---|
| Presentation | HTTP, JSON, auth, códigos de status | conter regra de negócio ou SQL |
| Application | Casos de uso e fronteira transacional | conhecer Flask ou SQLite |
| Domain | Regras de negócio | importar qualquer outra camada |
| Infrastructure | Persistência e segurança técnica | decidir regra de negócio |

O `bootstrap.py` (composition root) é o único lugar que enxerga todas as camadas. Trocar SQLite por
PostgreSQL significa escrever novos repositórios/UoW em `infrastructure/`, **sem tocar** em domínio,
aplicação ou API (os testes de serviço rodam contra a mesma interface).

## 3. Modelo de dados

**Razão (ledger) append-only + saldo materializado.**

- `ledger_entries`: fonte da verdade. Cada linha é imutável (triggers do banco bloqueiam `UPDATE`/`DELETE`).
  Guarda `sequence` por conta (1, 2, 3…), `amount_cents`, `balance_after_cents`, `recorded_at` e
  `idempotency_key`.
- `accounts.balance_cents` / `last_sequence`: saldo **materializado**, atualizado na mesma transação do
  lançamento. Torna a leitura do saldo atual O(1).

Por que não só somar o razão a cada consulta? Custo O(n) por leitura. Por que não só o saldo? Perde
auditoria e a consulta histórica. Manter os dois e **reconciliá-los** (`GET .../integrity`) dá
desempenho + rastreabilidade + detecção de corrupção.

**Saldo em um instante T:** como `recorded_at` é monótono por conta e `balance_after_cents` é gravado em
cada lançamento, o saldo em T é o `balance_after` do último lançamento com `recorded_at <= T`: uma busca
em índice `(account_id, recorded_at, sequence)`, **O(log n)**, sem varrer o histórico.

**Dinheiro:** inteiros em centavos (`int`), nunca `float`. A API aceita/devolve strings decimais
(`"10.50"`) e rejeita mais de 2 casas decimais.

## 4. Consistência, concorrência e falhas

### 4.1 Concorrência (duas operações na mesma conta)

Cada lançamento executa **uma transação** `BEGIN IMMEDIATE`: lê a conta, valida a regra, insere o
lançamento e atualiza o saldo. `IMMEDIATE` toma o lock de escrita no início, então escritores são
serializados e não existe o clássico *read-modify-write* perdido. Teste: 12 débitos simultâneos de R$ 3,00
sobre R$ 10,00 → exatamente 3 passam, saldo final R$ 1,00 (`tests/test_concurrency.py`).

Defesa em profundidade: o `UPDATE` do saldo só ocorre `WHERE last_sequence = <esperado>` (controle
otimista) e `UNIQUE(account_id, sequence)` impede sequências duplicadas no nível do banco. Se algo
escapar da serialização, vira `409` e não corrupção silenciosa. `CHECK(balance_cents >= 0)` é a última
barreira contra saldo negativo.

Leitores não bloqueiam escritores (modo WAL, leitura em *snapshot*).

### 4.2 Idempotência (retries seguros)

Em redes reais, o cliente pode reenviar um pedido cujo resultado não recebeu (timeout). Sem proteção,
um depósito seria creditado duas vezes. Por isso `POST /entries` **exige** `Idempotency-Key`:

- mesma chave + mesmo conteúdo → devolve o lançamento original (`200`, `Idempotent-Replayed: true`);
- mesma chave + conteúdo diferente → `409 idempotency_conflict` (bug do cliente, nunca processa);
- a unicidade `(account_id, idempotency_key)` é garantida pelo banco, então retries concorrentes
  também processam uma única vez (teste: 20 threads, 1 lançamento).

Observação: um pedido **recusado** (ex.: saldo insuficiente) não é memorizado; o retry reavalia a regra
com o saldo da hora, o que é o comportamento desejado.

### 4.3 Atomicidade e durabilidade

- Unit of Work: lançamento + saldo confirmam juntos ou nenhum dos dois (teste de rollback injetando falha).
- `PRAGMA synchronous = FULL` + WAL: `COMMIT` só retorna após `fsync`; queda de energia não perde o que
  foi confirmado ao cliente.

### 4.4 Cenários de falha

| Falha | Comportamento |
|---|---|
| Processo cai no meio da transação | Rollback automático; nada parcial. Cliente reenvia com a mesma chave |
| Resposta se perde (timeout de rede) | Cliente reenvia; idempotência evita duplicar |
| Banco ocupado/travado | Espera até `busy_timeout`; depois `503` + `Retry-After: 1` (retentável) |
| Banco indisponível | `/health/ready` retorna `503` (balanceador retira a instância); leituras e escritas falham de forma explícita, nunca com dado inventado |
| Saldo materializado divergir do razão | `GET /integrity` detecta, loga `ERROR`; o razão é a fonte da verdade e permite recomputar |
| Erro inesperado | `500` genérico com `request_id`; detalhes só no log (sem vazamento) |

Princípio: **falhar fechado**. Na dúvida, a operação é recusada e o cliente é informado, nunca
confirmada sem garantia.

## 5. Comportamento sob alta demanda

Implementado:
- Escritas por conta serializadas e curtas (uma transação, poucas linhas); leituras de saldo atual O(1).
- Saldo histórico O(log n); extrato paginado por cursor (`after` + `limit` ≤ 200).
- Limite de corpo de requisição (16 KB), validação antes de tocar no banco.
- *Backpressure*: sob contenção, `503` + `Retry-After` em vez de filas ilimitadas.
- O servidor embutido do Flask atende com threads;

Limite honesto: SQLite tem **um escritor por vez no banco inteiro** (não por conta). É suficiente para a
escala do desafio e para um único nó, mas é o primeiro gargalo real. O caminho de evolução está na seção 9.

## 6. Trade-offs principais

| Decisão | Ganho | Custo |
|---|---|---|
| Ledger append-only + saldo materializado | Auditoria, histórico, leitura rápida | Escrita em 2 tabelas (mesma transação) |
| Serializar escritas (`BEGIN IMMEDIATE`) | Corretude simples e provável | Throughput de escrita limitado a 1 nó |
| Idempotency-Key obrigatória | Retries seguros | Cliente precisa gerar/guardar chaves |
| Timestamp do servidor, sem retroatividade | Saldo histórico confiável e O(log n) | Backdating exige lançamento compensatório |
| SQLite | Zero infra, roda em qualquer máquina, ACID | Não escala horizontalmente (ver seção 9) |
| Flask síncrono | Simples, testável | Menos concorrência de I/O que async (irrelevante: gargalo é o banco) |
| Sem cheque especial | Regra simples e segura | Produto mais restrito |

## 7. Segurança

Resumo (detalhes em [SECURITY.md](SECURITY.md)): API key com comparação em tempo constante, CPF validado e
guardado só como HMAC+pepper e máscara, segredos por variável de ambiente, logs sem PII, headers de
segurança, erros sem vazamento de detalhes, entrada estritamente validada.

## 8. O que documentar para que outra pessoa evolua o sistema

Este repositório adota: README (como rodar/testar), este documento (por quê da estrutura), `DECISIONS.md`
(ADRs com alternativas), `API.md` (contrato), `SECURITY.md`, `OPERATIONS.md` (runbook), e testes como
documentação executável das regras (cada regra de negócio e cada cenário de falha tem um teste nomeado).
O essencial a registrar é sempre o **porquê** e os **limites conhecidos**, não só o como.

## 9. Evolução (fora do escopo, mas previsto)

1. **PostgreSQL:** novo `infrastructure/` (UoW + repositórios). Trocar `BEGIN IMMEDIATE` por
   `SELECT ... FOR UPDATE` na linha da conta: serialização **por conta** em vez de global. Réplicas de
   leitura para consultas de saldo histórico.
2. **Particionamento** por `account_id` (hash) quando um nó não bastar; a ordenação por conta já é
   independente entre contas.
3. **Outbox transacional** para publicar eventos (`EntryRecorded`) em fila/Kafka sem *dual write*.
4. **Transferências entre contas:** duas pernas (débito + crédito) na mesma transação, ou *saga* com
   compensação se contas ficarem em nós distintos.
5. **Autenticação por cliente** (OAuth2/mTLS) e autorização por conta, em vez de API key global.
6. **Rate limiting** no API gateway, *circuit breakers* para dependências externas, retenção/arquivamento
   do razão e snapshots periódicos de saldo.
7. **Múltiplas contas por documento, múltiplas moedas, cheque especial** (regras novas só em `domain/`).
