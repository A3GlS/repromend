# Arquitetura Técnica — Fase Inicial (v0.2)

A arquitetura segue um padrão **orientado a eventos com máquina de estados explícita**, separando claramente a biblioteca leve instalada na aplicação (`repromend.sdk`) do serviço orquestrador (`repromend.daemon`).

---

## 1. Fluxo Ponta a Ponta

1. **Ingestão, Persistência e Deduplicação (`sdk/middleware.py` -> `daemon/api.py`, `cooldown.py`, `storage.py`)**
   - O middleware ASGI captura exceções não tratadas, redige campos sensíveis (`password`, `token`, `cpf`, `cnpj`, etc.) e gera um `fingerprint` determinístico (`SHA-256` de `tipo_exceção:arquivo_culpado:função`).
   - O disparo para o daemon é assíncrono (*fire-and-forget* com timeout curto) para jamais derrubar ou atrasar a aplicação alvo.
   - Acesso (`daemon/auth.py`): com `REPROMEND_TOKEN` definido, `POST /events` e a API do painel exigem `Authorization: Bearer <token>` (o SDK envia o mesmo token); sem token, o daemon só atende clientes da própria máquina, e `repromend serve` recusa escutar fora de `127.0.0.1`.
   - O endpoint `POST /events` valida o escopo, verifica cooldown no SQLite, persiste o evento em `.repromend/events/<event_id>.json` (habilitando `repromend replay`) e enfileira o job.

   - **Triagem (`daemon/triage.py`)**, antes da escolha do agente: o SDK envia a cadeia de exceções (tipo, módulo, mensagem, URL chamada sem query e status HTTP). Regras determinísticas reconhecem falhas de terceiros (timeout, conexão, HTTP 429/401/403/5xx, banco inacessível, Supabase pausado) e os serviços declarados em `external_services`. Nesses casos o incidente termina como `external`, com diagnóstico e ação, sem LLM, sandbox nem PR; o cooldown é por serviço (`external:<serviço>:<categoria>`).

2. **Resolução de Escopo e Memória (`daemon/scope/ast_mapper.py`)**
   - Localiza o agente responsável pelo `culprit_file`.
   - Carrega o código-fonte restrito aos arquivos do módulo, extrai apenas as **assinaturas públicas via `ast`** dos arquivos em `read_only_context` e lê a memória persistente em `<REPROMEND_STATE_DIR>/memory/<agente>.md` (padrão `.repromend/`, fora do repositório alvo, que pode estar montado `:ro`).

3. **Provisionamento da Sandbox Efêmera (`daemon/sandbox/runner.py`)**
   - Clona o repositório local (montado em `:ro`) para um workspace temporário no `commit_sha` exato do incidente.
   - Cria uma rede Docker efêmera com `internal=True` (permite comunicação `app <-> postgres`, mas bloqueia 100% de saída para a internet).
   - Sobe um container `postgres:16-alpine` com dados em memória RAM (`tmpfs`) e aguarda `pg_isready`.
   - Sobe o container da aplicação com `cap_drop=["ALL"]`, limites de CPU, memória e `pids_limit=128`.
   - Passa ao container `DATABASE_URL` (driver psycopg), `REPROMEND_PG_URL` (libpq pura) e `REPROMEND_PG_HOST/PORT/USER/PASSWORD/DB`, mais o que estiver em `sandbox.env` (que vence as geradas).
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
   - Com a suíte verde, o invariante aprendido é gravado em `<REPROMEND_STATE_DIR>/memory/<agente>.md`.
   - `GitHubPRCreator` cria a branch `repromend/<agente>/<fingerprint>-<event>`, commita o teste de regressão + patches e abre o Pull Request no GitHub (ou gera um rascunho local em `.repromend/pr_drafts/` se estiver em modo *dry-run* ou sem `GITHUB_TOKEN`).
   - O `HealingOutcome` final (incluindo URL do PR) é salvo em `.repromend/outcomes/<event_id>.json` e consultável via `GET /incidents`.

   - **Alertas (`daemon/alerts.py`):** com `REPROMEND_ALERT_WEBHOOK_URL`, cada desfecho (`external`, `fixed`, `not_fixed`, `error`) vira um `POST` JSON com texto pronto, ação e link do painel; o resultado do envio entra na linha do tempo e uma falha no envio nunca interrompe o ciclo.

7. **Painel (`daemon/ui/index.html` + `GET /api/...`)**
   - Cada passo do ciclo (evento recebido, contexto montado, pedidos ao modelo, execuções da sandbox, RED, GREEN, PR ou erro) é gravado em `.repromend/progress/<event_id>.jsonl`.
   - `GET /ui` serve uma página HTML única, sem build, que lê `GET /api/info`, `GET /api/incidents` e `GET /api/incidents/<id>` a cada 2 s. A página em si não tem dados; as rotas da API seguem a mesma regra de acesso do `/events`.

---

### Limitações conhecidas

- O contexto enviado ao modelo é lido da cópia de trabalho do repositório, não do `commit_sha` do incidente; a sandbox roda no commit do incidente.
- Os ciclos de correção rodam em *background tasks* do próprio daemon, limitados por `REPROMEND_MAX_CONCURRENT_JOBS` (padrão 1); os demais esperam com o passo `queued`. Sem fila externa: no início, antes de aceitar eventos, o daemon remove os containers e redes da sandbox que ele mesmo deixou ao ser interrompido (label `repromend.sandbox=daemon-<hash da pasta de estado>`; os de outro daemon e os do `repromend replay` ficam). Depois, retoma em ordem de chegada os incidentes sem desfecho nem erro (passo `resumed`), exceto os com mais de `REPROMEND_RESUME_MAX_AGE_HOURS` (padrão 24) e os já retomados duas vezes. Um ciclo retomado recomeça do zero.
- Dados de fora no prompt (`orchestrator/untrusted.py`): o evento, a saída da sandbox e a memória do módulo vão entre `<DADO_EXTERNO_<nonce>>`, com um nonce novo a cada ciclo. Cabeçalhos ficam de fora (só `Content-Type`), e o corpo é cortado em 4.000 caracteres. Trechos com cara de instrução viram o passo `suspicious_input` e um aviso no PR. A memória do módulo guarda uma linha curta por nota, e patch com Python inválido é barrado antes da sandbox.
- O cooldown decide e registra numa transação SQLite (`BEGIN IMMEDIATE`): numa rajada de erros iguais, só um vira incidente.

---

## 2. Stack da Fase Inicial

| Camada | Tecnologia | Papel |
| :--- | :--- | :--- |
| API & Daemon | Python 3.11+ / 3.12+ + FastAPI + Uvicorn | Ingestão assíncrona, healthcheck e consulta de incidentes |
| Cooldown & Persistência | SQLite + JSON (`EventStore`) | Deduplicação e histórico local para `repromend replay` |
| Contratos & Validação | Pydantic v2 + PyYAML | Schemas tipados para config, eventos e saídas estruturadas |
| Camada de LLM | LiteLLM | Abstração multi-provedor (Anthropic, OpenAI, Gemini, Ollama) |
| Leitura de Escopo | `ast` (stdlib) | Extração de assinaturas de fronteira |
| Sandbox | Docker SDK (`docker-py`) | Rede `internal=True`, Postgres em `tmpfs` e limites cgroups |
| Qualidade | Pytest + Ruff | Feedback determinístico sub-segundo dentro da sandbox |
| CLI & VCS | Typer + PyGithub | Comandos operacionais e abertura automática de PRs |
