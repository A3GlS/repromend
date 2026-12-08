# Arquitetura Técnica (v0.1)

A arquitetura segue um padrão **orientado a eventos com máquina de estados explícita**, separando claramente a biblioteca leve instalada na aplicação (`codeguard.sdk`) do serviço orquestrador (`codeguard.daemon`).

---

## 1. Fluxo Ponta a Ponta

1. **Ingestão e Deduplicação (`sdk/middleware.py` -> `daemon/api.py` + `daemon/cooldown.py`)**
   - O middleware ASGI captura exceções não tratadas, redige campos sensíveis (`password`, `token`, `cpf`, `cnpj`, etc.) e gera um `fingerprint` determinístico (`SHA-256` de `tipo_exceção:arquivo_culpado:função`).
   - O disparo para o daemon é assíncrono (*fire-and-forget* com timeout curto) para jamais derrubar ou atrasar a aplicação alvo.
   - O endpoint `POST /events` descarta imediatamente eventos fora de qualquer `owner_paths` ou dentro da janela de `cooldown_minutes` registrada no SQLite.

2. **Resolução de Escopo e Memória (`daemon/scope/ast_mapper.py`)**
   - Localiza o agente responsável pelo `culprit_file`.
   - Carrega o código-fonte restrito aos arquivos do módulo, extrai apenas as **assinaturas públicas via `ast`** dos arquivos em `read_only_context` (economizando tokens) e lê a memória persistente em `.codeguard/memory/<agente>.md`.

3. **Provisionamento da Sandbox Efêmera (`daemon/sandbox/runner.py`)**
   - Clona o repositório local (montado em `:ro`) para um workspace temporário no `commit_sha` exato do incidente.
   - Cria uma rede Docker efêmera com `internal=True` (permite comunicação `app <-> postgres`, mas bloqueia 100% de saída para a internet).
   - Sobe um container `postgres:16-alpine` com dados em memória RAM (`tmpfs`) e aguarda `pg_isready`.
   - Sobe o container da aplicação com `cap_drop=["ALL"]`, limites de CPU, memória e `pids_limit=128`.

4. **Fase RED — Reprodução Obrigatória (`daemon/orchestrator/loop.py`)**
   - O LLM propõe um teste `pytest` estruturado (schema `ReproTestProposal`).
   - O runner executa `setup_commands` (ex.: `alembic upgrade head` + seed) e roda o novo teste.
   - **Regra de ouro:** se o teste passar ou falhar por um motivo diferente da `exception_type` original, o ciclo é abortado (`repro_failed`), impedindo patches baseados em suposições.

5. **Fase GREEN — Iteração com Guardrails (`daemon/orchestrator/loop.py`)**
   - Até `max_iterations` tentativas, o LLM recebe o `stdout/stderr` real e devolve um `PatchProposal` validado por Pydantic.
   - Antes de gravar qualquer arquivo, o validador de guardrails bloqueia:
     - alterações fora de `owner_paths`;
     - tentativas de *path traversal* (`..`);
     - alterações acima de `max_files_modified`.
   - A sandbox reexecuta `lint_command` (`ruff`), teste de reprodução, suíte unitária (`unit`) e testes de contrato (`contract`).

6. **Memória e Entrega Auditável (`daemon/vcs/github_pr.py`)**
   - Com todas as etapas verdes, o invariante aprendido é registrado em `.codeguard/memory/<agente>.md`.
   - Os patches + teste de regressão seguem para a criação da branch e Pull Request auditável no GitHub (sem *auto-merge*).

---

## 2. Stack Escolhida para o MVP

| Camada | Tecnologia | Papel |
| :--- | :--- | :--- |
| API & Daemon | Python 3.12+ + FastAPI + Uvicorn | Ingestão assíncrona de webhooks e healthcheck |
| Cooldown & Estado | SQLite (stdlib) | Deduplicação de incidentes sem infraestrutura extra |
| Contratos & Validação | Pydantic v2 + PyYAML | Schemas tipados para configuração, eventos e saídas do LLM |
| Camada de LLM | LiteLLM | Abstração multi-provedor (Anthropic, OpenAI, Gemini, Ollama) |
| Leitura de Escopo | `ast` (stdlib) | Extração de assinaturas de fronteira (futuro: Tree-sitter) |
| Sandbox | Docker SDK (`docker-py`) | Containers descartáveis, rede `internal=True`, Postgres em `tmpfs` |
| Qualidade | Pytest + Ruff | Validação determinística rápida dentro da sandbox |
| CLI & VCS | Typer + PyGithub | Interface de linha de comando e automação de Pull Requests |

---

## 3. Estratégias de Banco Postgres na Sandbox

1. **Postgres efêmero em `tmpfs` (padrão do MVP):** sobe em ~1,5 a 3 s em memória RAM, aplica migrations + seed mock, roda testes e é destruído ao final. Isolamento absoluto e zero resíduos.
2. **Evolução futura (`CREATE DATABASE ... TEMPLATE`):** para ERPs com dezenas de migrations pesadas, manter um container Postgres dedicado com um banco base já populado permite clonar bancos de teste em menos de 300 ms.

---

## 4. Princípio de Desacoplamento

O **CodeGuard Agent** deve viver sempre em um repositório separado da aplicação alvo (como o ERP). A aplicação alvo só enxerga o SDK (middleware) e o arquivo declarativo `agent-scope.yaml`; o daemon monta o repositório alvo em modo somente leitura (`:ro`), garantindo que a árvore de trabalho local do desenvolvedor nunca seja modificada diretamente.
