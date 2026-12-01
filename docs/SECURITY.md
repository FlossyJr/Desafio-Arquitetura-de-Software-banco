# Segurança

## Dados sensíveis

| Dado | Tratamento |
|---|---|
| CPF | Validado (dígitos verificadores). **Nunca persistido nem logado em claro.** Guardamos `HMAC-SHA256(cpf, pepper)` (unicidade) e a máscara `***.982.247-**` (exibição). O pepper vem de variável de ambiente, fora do banco |
| Nome do titular | Persistido em claro (precisa ser exibido). Em produção: criptografia de disco/coluna com chave em KMS |
| Valores/saldos | Sem proteção especial além de acesso autenticado; integridade garantida por constraints |
| Segredos (API keys, pepper) | Só por ambiente; a aplicação recusa iniciar sem eles (exceto `BANK_ENV=development`) |

## Controles implementados

- **Autenticação:** API key em `X-API-Key`, comparação em tempo constante (`hmac.compare_digest`) para
  evitar timing attacks. Suporta múltiplas chaves (rotação sem downtime).
- **Validação estrita de entrada:** tipos, tamanhos, formato monetário, CPF, `Idempotency-Key`,
  limite de 16 KB por requisição. Consultas SQL **sempre parametrizadas** (sem injeção).
- **Integridade:** razão append-only imposto pelo banco; `CHECK`s e `UNIQUE`s como última barreira.
- **Erros seguros:** `500` genérico com `request_id`; stack trace só no log do servidor.
- **Logs:** estruturados, com `request_id`, método, rota, status e duração. **Sem corpo de requisição,
  CPF, nome ou chaves.** IDs de conta (UUID) são pseudônimos.
- **Headers:** `Cache-Control: no-store` (respostas financeiras não ficam em cache) e `nosniff`.

## Ameaças consideradas

| Ameaça | Mitigação |
|---|---|
| Vazamento do banco | CPF só como HMAC com pepper externo; sem CPF em claro |
| Reenvio/replay de pedido | Idempotency-Key + fingerprint |
| Duplo gasto por concorrência | Transação serializada + constraints |
| Adulteração do histórico | Triggers append-only + `/integrity` |
| Brute force de API key | Chaves longas e aleatórias; rate limiting no gateway (recomendado) |
| Enumeração de contas | IDs UUIDv4 não sequenciais; `404` uniforme |

## Fora de escopo (recomendado para produção)

TLS terminado no gateway/proxy (**obrigatório**), mTLS ou OAuth2 por cliente com autorização por conta,
rate limiting, WAF, criptografia em repouso, KMS/rotação automática de segredos, trilha de auditoria
imutável externa, conformidade LGPD (base legal, retenção, direitos do titular), pentest.
