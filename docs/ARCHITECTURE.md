# Arquitetura Técnica — Fase Inicial (v0.2)

A arquitetura segue um padrão **orientado a eventos com máquina de estados explícita**, separando claramente a biblioteca leve instalada na aplicação (`codeguard.sdk`) do serviço orquestrador (`codeguard.daemon`).

---

## 1. Fluxo Ponta a Ponta

1. **Ingestão, Persistência e Deduplicação (`sdk/middleware.py` -> `daemon/api.py`, `cooldown.py`, `storage.py`)**
   - O middleware ASGI captura exceções não tratadas, redige campos sensíveis (`password`, `token`, `cpf`, `cnpj`, etc.) e gera um `fingerprint` determinístico (`SHA-256` de `tipo_exceção:arquivo_culpado:função`).
   - O disparo para o daemon é assíncrono (*fire-and-forget* com timeout curto) para jamais derrubar ou atrasar a aplicação alvo.
   - O endpoint `POST /events` valida o escopo, verifica cooldown no SQLite, persiste o evento em `.codeguard/events/<event_id>.json` (habilitando `codeguard replay`) e enfileira o job.

2. **Resolução de Escopo e Memória (`daemon/scope/ast_mapper.py`)**
   - Localiza o agente responsável pelo `culprit_file`.
   - Carrega o código-fonte restrito aos arquivos do módulo, extrai apenas as **assinaturas públicas via `ast`** dos arquivos em `read_only_context` e lê a memória persistente em `<CODEGUARD_STATE_DIR>/memory/<agente>.md` (padrão `.codeguard/`, fora do repositório alvo, que pode estar montado `:ro`).

3. **Provisionamento da Sandbox Efêmera (`daemon/sandbox/runner.py`)**
   - Clona o repositório local (montado em `:ro`) para um workspace temporário no `commit_sha` exato do incidente.
   - Cria uma rede Docker efêmera com `internal=True` (permite comunicação `app <-> postgres`, mas bloqueia 100% de saída para a internet).
   - Sobe um container `postgres:16-alpine` com dados em memória RAM (`tmpfs`) e aguarda `pg_isready`.
   - Sobe o container da aplicação com `cap_drop=["ALL"]`, limites de CPU, memória e `pids_limit=128`.
   - Passa ao container `DATABASE_URL` (driver psycopg), `CODEGUARD_PG_URL` (libpq pura) e `CODEGUARD_PG_HOST/PORT/USER/PASSWORD/DB`, mais o que estiver em `sandbox.env` (que vence as geradas).
   - Cada comando (setup, lint e cada etapa de teste) tem o limite de `sandbox.timeout_seconds`; estourado, o container é derrubado e a etapa falha com código `124`.

4. **Fase RED — Reprodução Obrigatória (`daemon/orchestrator/loop.py`)**
   - O LLM propõe um teste `pytest` estruturado (`ReproTestProposal`).
   - O runner executa `setup_commands` e roda o teste.
   - **Regra de ouro:** se o teste passar ou falhar por motivo diferente da `exception_type` original, o ciclo é abortado (`repro_failed`).

5. **Fase GREEN — Iteração com Guardrails (`daemon/orchestrator/loop.py`)**
   - Até `max_iterations` tentativas, o LLM recebe `stdout/stderr` real e devolve um `PatchProposal` validado por Pydantic.
   - O validador de guardrails bloqueia alterações fora de `owner_paths`, *path traversal* (`..`) ou acima de `max_files_modified`.
   - A sandbox executa `lint_command`, teste de reprodução, `unit` e `contract`.

6. **Memória e Entrega Auditável (`daemon/vcs/github_pr.py` + `daemon/storage.py`)**
   - Com a suíte verde, o invariante aprendido é gravado em `<CODEGUARD_STATE_DIR>/memory/<agente>.md`.
   - `GitHubPRCreator` cria a branch `codeguard/<agente>/<fingerprint>-<event>`, commita o teste de regressão + patches e abre o Pull Request no GitHub (ou gera um rascunho local em `.codeguard/pr_drafts/` se estiver em modo *dry-run* ou sem `GITHUB_TOKEN`).
   - O `HealingOutcome` final (incluindo URL do PR) é salvo em `.codeguard/outcomes/<event_id>.json` e consultável via `GET /incidents`.

---

## 2. Stack da Fase Inicial

| Camada | Tecnologia | Papel |
| :--- | :--- | :--- |
| API & Daemon | Python 3.11+ / 3.12+ + FastAPI + Uvicorn | Ingestão assíncrona, healthcheck e consulta de incidentes |
| Cooldown & Persistência | SQLite + JSON (`EventStore`) | Deduplicação e histórico local para `codeguard replay` |
| Contratos & Validação | Pydantic v2 + PyYAML | Schemas tipados para config, eventos e saídas estruturadas |
| Camada de LLM | LiteLLM | Abstração multi-provedor (Anthropic, OpenAI, Gemini, Ollama) |
| Leitura de Escopo | `ast` (stdlib) | Extração de assinaturas de fronteira |
| Sandbox | Docker SDK (`docker-py`) | Rede `internal=True`, Postgres em `tmpfs` e limites cgroups |
| Qualidade | Pytest + Ruff | Feedback determinístico sub-segundo dentro da sandbox |
| CLI & VCS | Typer + PyGithub | Comandos operacionais e abertura automática de PRs |
