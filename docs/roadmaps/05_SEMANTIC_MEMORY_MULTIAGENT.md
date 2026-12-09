# Roadmap Etapa 5 (v0.7.0) — Memória Semântica e Coordenação Multi-Agente

## 1. Objetivo
Evoluir o conhecimento do agente de um arquivo Markdown plano (`.repromend/memory/<agente>.md`) para uma **memória semântica estruturada** e permitir que agentes de módulos vizinhos (ex.: `estoque` e `pedidos`) coordenem diagnósticos quando um bug cruza a fronteira entre domínios.

---

## 2. Pré-requisitos
- Histórico acumulado de incidentes resolvidos e rejeitados.
- Suporte a testes de contrato entre módulos funcionando.

---

## 3. Escopo Técnico e Arquitetura

### 3.1 Memória Vetorial e Feedback de Revisão (`daemon/memory/`)
- Armazenamento híbrido (texto + embeddings) usando `sqlite-vec` (local) ou `pgvector` (servidor).
- Três tipos de memória indexada por módulo:
  1. **Invariantes de domínio:** regras de negócio confirmadas em PRs aceitos.
  2. **Padrões de incidentes resolvidos:** stack trace -> causa raiz -> patch vencedor.
  3. **Anti-padrões (Feedback negativo):** comentários de humanos rejeitando ou pedindo alterações em PRs do agente (via webhook de PR review), evitando repetir erros de estilo ou arquitetura.

### 3.2 Coordenação Multi-Agente (`daemon/orchestrator/coordinator.py`)
- Quando o agente `A` (ex.: `estoque`) encontra uma falha cujo `contract` quebra no módulo `B` (`pedidos`) ou cuja origem do dado inválido vem de `B`:
  - Em vez de violar o `owner_paths`, o agente `A` abre um **pedido de diagnóstico cruzado** para o agente `B`.
  - O coordenador executa uma rodada conjunta onde cada agente edita apenas seus próprios arquivos, valida a suíte combinada na sandbox e abre um PR único claramente dividido por escopo de aprovação (`CODEOWNERS`).

---

## 4. Plano de Entregas (Checklist)

- [ ] **5.1 Motor de Memória Vetorial:** Substituir leitura bruta do Markdown por busca semântica Top-K (usando `sqlite-vec` + embeddings via LiteLLM), mantendo exportação legível para Git.
- [ ] **5.2 Loop de Aprendizado com Reviews Humanos:** Ingerir eventos `pull_request_review` do GitHub para gravar preferências e correções feitas pelos mantenedores.
- [ ] **5.3 Protocolo de Hand-off entre Agentes:** Definir schema `CrossModuleDiagnosisRequest` quando a causa raiz apontar para um arquivo em `read_only_context` pertencente a outro agente.
- [ ] **5.4 Validação Conjunta na Sandbox:** Permitir que o coordenador mescle patches de 2 agentes respeitando o `owner_paths` de cada um individualmente.

---

## 5. Riscos e Mitigações
- **Poluição de memória (invariantes errados persistidos):** Só promover um invariante para "confirmado" após o PR correspondente ser mergeado (enquanto aberto, fica em estado `tentative`).
- **Loops infinitos entre dois agentes:** Limitar a profundidade de coordenação a 1 salto (`max_handoff_depth = 1`) e máximo de 2 agentes por incidente.

---

## 6. Critérios de Pronto (Definition of Done)
- [ ] Um bug que nasce em `pedidos` e estoura em `estoque` é roteado via hand-off para o agente correto sem violar `owner_paths`.
- [ ] Comentário de revisão rejeitando uma abordagem em um PR faz o agente evitar aquela mesma abordagem em incidentes futuros.
