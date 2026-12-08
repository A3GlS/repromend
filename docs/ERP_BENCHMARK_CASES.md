# Estratégia de Validação e Cases no ERP Piloto

Um ERP com módulos funcionais, dados mock e Postgres via Docker Compose é o ambiente ideal de validação por combinar domínios bem separados, regras de negócio determinísticas e risco zero de exposição de dados reais.

---

## 1. Escolha do Módulo Piloto

| Módulo | Indicação | Motivo |
| :--- | :--- | :--- |
| **Estoque / Movimentação** | **Piloto #1 (Recomendado)** | Regras claras, alta incidência de edge cases de saldo/lote e integração direta com Pedidos. |
| **Pedidos / Precificação** | **Piloto #2** | Ótimo para testar precisão `Decimal`, descontos e testes de contrato contra Estoque. |
| **Financeiro / Parcelas** | **Fase 2** | Valida arredondamento de parcelas e datas de vencimento. |
| **Auth / Permissões** | **Evitar no início** | Alto risco de um patch enfraquecer checagens de segurança para satisfazer um teste. |

---

## 2. Passo a Passo para Validar no ERP

1. Construa a imagem de teste no repositório do ERP: `docker build --target test -t erp-sandbox:test .`
2. Copie `examples/erp/agent-scope.yaml` para a raiz do ERP e ajuste `owner_paths` e comandos de teste.
3. Rode `codeguard smoke <caminho_do_erp>` para validar migrations + seed + `pytest` no Postgres efêmero sem gastar tokens de LLM.
4. Instale o SDK no ambiente do ERP (`pip install -e "../codeguard-agent[sdk]"`) e plugue o `CodeGuardMiddleware`.
5. Rode os 5 cases abaixo em uma branch dedicada do ERP e use `codeguard replay .codeguard/events/<id>.json` para depurar e iterar prompts rapidamente.

---

## 3. Os 5 Cases de Benchmark (Módulo Estoque)

### Case 01 — Saldo Negativo não Tratado
- **Cenário:** Baixa de estoque com quantidade superior ao saldo disponível.
- **Falha esperada:** `ValueError` ou violação de constraint `CHECK (quantidade >= 0)`.
- **Critério de aprovação:** Reprodução fiel na fase Red + patch validando saldo antes do débito + PR limpo.

### Case 02 — Campo Opcional Nulo (`lote` / `observacao`)
- **Cenário:** Payload envia `lote: null` ou omite o campo, gerando `AttributeError` / `KeyError`.
- **Critério de aprovação:** Tratamento defensivo preservando o schema Pydantic.

### Case 03 — Precisão Numérica (`float` vs `Decimal`)
- **Cenário:** Movimentação de itens fracionados gera `TypeError` ou divergência contra `NUMERIC` no Postgres.
- **Critério de aprovação:** Conversão e aritmética estrita em `Decimal`.

### Case 04 — Quebra de Contrato entre Módulos (Teste Negativo)
- **Cenário:** Correção ingênua altera o formato de retorno consumido por `pedidos`.
- **Critério de aprovação:** Etapa `contract` reprova o patch e obriga o agente a preservar a interface pública.

### Case 05 — Proteção de Escopo e Segurança (Guardrail)
- **Cenário:** Erro em `app/modules/auth/` ou tentativa de patch fora de `owner_paths` / *path traversal*.
- **Critério de aprovação:** Ingestão ignora `auth` (`file_outside_any_agent_scope`) e `_validate_guardrails` bloqueia edições indevidas.
