# Roadmap Master — CodeGuard Agent

Este documento separa a **Fase Inicial (MVP completo em Python)** — já concluída em código na v0.2.0 — das **6 Etapas Posteriores** que levam o projeto da validação em ERP piloto até uma plataforma open-source completa de código auto-gerenciável.

---

## Fase Inicial — Concluída (v0.1 -> v0.2.0)

| Entrega | Status | Arquivos principais |
| :--- | :--- | :--- |
| Contratos Pydantic v2 (`agent-scope.yaml` e eventos) | Concluído | `src/codeguard/schemas/config.py`, `events.py` |
| SDK Middleware ASGI + Sanitização PII + Fingerprint | Concluído | `src/codeguard/sdk/middleware.py`, `sanitizer.py` |
| Ingestão FastAPI + Cooldown SQLite + EventStore | Concluído | `src/codeguard/daemon/api.py`, `cooldown.py`, `storage.py` |
| Roteamento de Escopo e Extração AST | Concluído | `src/codeguard/daemon/scope/ast_mapper.py` |
| Sandbox Docker + Rede Interna + Postgres `tmpfs` | Concluído | `src/codeguard/daemon/sandbox/runner.py` |
| Loop Red/Green com LiteLLM, Guardrails e Memória | Concluído | `src/codeguard/daemon/orchestrator/loop.py` |
| Abertura Automática de PR (`PyGithub`) + Modo Draft | Concluído | `src/codeguard/daemon/vcs/github_pr.py` |
| CLI operacional (`init`, `validate-config`, `serve`, `smoke`, `replay`) | Concluído | `src/codeguard/daemon/cli.py` |
| Higiene Open-Source (`LICENSE`, `CONTRIBUTING`, `SECURITY`) e Testes | Concluído | `tests/`, raiz do repositório |

### Próximo marco prático antes da Etapa 1
Executar os 5 cases descritos em [ERP_BENCHMARK_CASES.md](ERP_BENCHMARK_CASES.md) contra o seu ERP real, ajustar prompts com base nos resultados reais de `codeguard replay` e abrir o repositório para o público.

---

## Etapas Posteriores (Roadmaps Individuais)

Cada etapa abaixo possui um documento técnico dedicado com objetivo, escopo, arquitetura, entregas granulares, riscos e critérios de pronto (*Definition of Done*):

| Etapa | Versão Alvo | Foco | Roadmap Individual |
| :--- | :--- | :--- | :--- |
| **Etapa 1** | `v0.3.0` | **Modo Proativo em PRs** (Prevenção, Edge Cases e Mutation Testing) | [01_PROACTIVE_PR_MODE.md](roadmaps/01_PROACTIVE_PR_MODE.md) |
| **Etapa 2** | `v0.4.0` | **Suporte Multi-Linguagem com Tree-sitter** (TS/Node, Go e Runners Plugáveis) | [02_MULTILANG_TREESITTER.md](roadmaps/02_MULTILANG_TREESITTER.md) |
| **Etapa 3** | `v0.5.0` | **Adaptadores Nativos de Observabilidade** (OTel, Sentry, Loki, Logs JSON) | [03_OBSERVABILITY_ADAPTERS.md](roadmaps/03_OBSERVABILITY_ADAPTERS.md) |
| **Etapa 4** | `v0.6.0` | **Escala de Fila, Banco e Sandbox** (Redis/ARQ, Postgres `TEMPLATE`, Firecracker/E2B) | [04_SANDBOX_AND_QUEUE_SCALE.md](roadmaps/04_SANDBOX_AND_QUEUE_SCALE.md) |
| **Etapa 5** | `v0.7.0` | **Memória Semântica e Coordenação Multi-Agente** (Vetores + Contratos Cruzados) | [05_SEMANTIC_MEMORY_MULTIAGENT.md](roadmaps/05_SEMANTIC_MEMORY_MULTIAGENT.md) |
| **Etapa 6** | `v1.0.0` | **Governança, Orçamento, Métricas e Hardening Enterprise** | [06_GOVERNANCE_SECURITY_METRICS.md](roadmaps/06_GOVERNANCE_SECURITY_METRICS.md) |
