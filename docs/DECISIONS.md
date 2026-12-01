# Registro de decisões (ADRs)

Formato: contexto → decisão → alternativas descartadas → consequências.

## ADR-001: Arquitetura em camadas com inversão de dependência
**Contexto:** utilizado devido a simplicidade e minha familiaridade com essa arquitetura, além de facilitar as alterações no código devido a tendencia dos impactos serem localizados.
**Decisão:** quatro camadas (presentation, application, domain, infrastructure); o domínio define portas
(`ports.py`) e a infraestrutura as implementa; ligação no `bootstrap.py`.
**Descartado:** camadas "puras" sem inversão (domínio dependendo do banco), que acopla regra a SQL.
**Consequências:** regras testáveis isoladamente; troca de banco localizada; um pouco mais de arquivos.

## ADR-002: Python + Flask
**Decisão:** Flask (WSGI) pela simplicidade e superfície pequena. O gargalo do sistema é o banco, não
I/O de rede, então um framework async não traria ganho real.
**Descartado:** FastAPI (ótima opção, validação via Pydantic; descartado aqui para manter o projeto com
**uma** dependência e 100% verificável offline); Django (pesado demais para o escopo).

## ADR-003: Ledger append-only + saldo materializado
**Decisão:** lançamentos imutáveis (triggers) e saldo por conta atualizado na mesma transação,
reconciliável via `/integrity`.
**Descartado:** (a) só saldo mutável: sem auditoria nem histórico; (b) só somar o razão: leitura O(n);
(c) event sourcing completo com CQRS: complexidade desproporcional ao problema.

## ADR-004: Dinheiro em centavos inteiros
**Decisão:** `int` em centavos no domínio e no banco; strings decimais na API.
**Descartado:** `float` (erros de arredondamento); `Decimal` no banco (SQLite não tem tipo nativo, viraria float).

## ADR-005: Serialização de escritas via transação IMMEDIATE
**Decisão:** `BEGIN IMMEDIATE` + checagem otimista de `last_sequence` + constraints.
**Descartado:** locks em memória na aplicação (não funcionam com múltiplos processos/nós);
retry otimista puro (mais complexo sem ganho nesta escala).
**Consequência:** um escritor por vez no banco; mitigação na seção 9 do ARCHITECTURE.

## ADR-006: Idempotency-Key obrigatória
**Decisão:** header obrigatório, escopo por conta, comparação por *fingerprint* do conteúdo.
**Descartado:** deduplicar por (valor + janela de tempo), que gera falsos positivos (dois depósitos
legítimos iguais) e falsos negativos.

## ADR-007: Timestamp definido pelo servidor, monótono por conta
**Decisão:** `recorded_at = max(agora, último_lançamento)`. Sem backdating; correção por estorno.
**Motivo:** garante que ordem por `sequence` = ordem por tempo, o que viabiliza o saldo histórico O(log n)
e evita fraude/erro por data forjada. **Custo:** relógio não é fonte de verdade jurídica; em produção usar
NTP e, se necessário, relógio híbrido.

## ADR-008: Segurança de dados pessoais
**Decisão:** CPF validado; persistido só como HMAC-SHA256(pepper) + versão mascarada; segredos por
variável de ambiente; app não inicia sem segredos fora do modo desenvolvimento.
**Descartado:** guardar CPF em claro; hash simples sem pepper (vulnerável a dicionário, CPF tem só ~10⁹ valores).
**Limite:** o nome do titular fica em claro no banco; em produção usar criptografia de disco/coluna (KMS).

## ADR-009: Uma conta por documento
**Decisão:** `UNIQUE(document_hash)` para simplificar o desafio. Relaxar é mudar uma constraint e o caso de uso.

## ADR-010: Sem saldo negativo
**Decisão:** débito acima do saldo é recusado (`422 insufficient_funds`); `CHECK (balance_cents >= 0)` como
última barreira no banco.

## ADR-011: SQLite como banco do desafio
**Decisão:** ACID, durável (WAL + `synchronous=FULL`), zero infraestrutura: qualquer avaliador roda com
um comando. Acesso atrás de portas, portanto migrável (ver ARCHITECTURE §9).
