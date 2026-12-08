# CodeGuard Agent

> **Guardião autônomo open-source de debug em tempo real com escopo declarativo por módulo.**

O **CodeGuard Agent** é uma alternativa open-source, *self-hosted* e agnóstica de telemetria/LLM a ferramentas proprietárias como *Sentry Seer Autofix* e *Datadog Bits Code*.

Em vez de expor o repositório inteiro para um agente genérico, você designa **agentes especialistas para módulos específicos** do seu código (ex.: `estoque`, `pedidos`, `billing`) por meio de um arquivo declarativo (`agent-scope.yaml`). Cada agente aprende os invariantes da sua área, escuta exceções em tempo real, reproduz o bug em uma **sandbox Docker isolada com Postgres efêmero**, valida a correção contra testes unitários e de contrato e abre um **Pull Request auditável no GitHub**.

---

## Status atual — Fase Inicial Concluída (v0.2.0)

Toda a base funcional ponta a ponta para Python/FastAPI + Postgres está pronta:

- **SDK leve (`codeguard.sdk`):** Middleware ASGI puro com sanitização recursiva de PII e fingerprint determinístico.
- **Ingestão e persistência (`daemon/api.py`, `cooldown.py`, `storage.py`):** Webhook `POST /events`, cooldown SQLite por fingerprint, salvamento de eventos/resultados em `.codeguard/` e endpoint `GET /incidents`.
- **Contexto cirúrgico (`scope/ast_mapper.py`):** Roteamento por `owner_paths`, leitura do módulo e extração de assinaturas públicas via `ast` para dependências `read_only_context`.
- **Sandbox isolada (`sandbox/runner.py`):** Clone local no `commit_sha`, rede Docker `internal=True`, Postgres efêmero em `tmpfs` e execução sequencial (`setup -> lint -> repro -> unit -> contract`).
- **Loop Red/Green (`orchestrator/loop.py`):** Contratos estruturados Pydantic v2 via LiteLLM, reprodução obrigatória do bug, guardrails contra escrita fora de escopo/*path traversal* e memória evolutiva do módulo.
- **Entrega VCS (`vcs/github_pr.py`):** Abertura automática de branch, commits e Pull Request no GitHub via `PyGithub` (com modo *dry-run* local para testes sem token).
- **CLI completo (`daemon/cli.py`):** `codeguard init`, `validate-config`, `serve`, `smoke` e `replay`.

---

## Estrutura do repositório

```text
codeguard-agent/
├── LICENSE / CONTRIBUTING.md / SECURITY.md
├── docs/
│   ├── VISION_AND_MARKET.md               # Visão completa e comparativo de mercado
│   ├── ARCHITECTURE.md                    # Arquitetura técnica da fase inicial
│   ├── ERP_BENCHMARK_CASES.md             # Estratégia e 5 cases de benchmark no ERP piloto
│   ├── ROADMAP.md                         # Roadmap Master (Fase Inicial + Índice Posterior)
│   └── roadmaps/
│       ├── 01_PROACTIVE_PR_MODE.md        # Etapa 1 (v0.3): Modo Proativo em PRs e Mutation Testing
│       ├── 02_MULTILANG_TREESITTER.md     # Etapa 2 (v0.4): Multi-linguagem com Tree-sitter
│       ├── 03_OBSERVABILITY_ADAPTERS.md   # Etapa 3 (v0.5): OTel, Sentry, Loki e Logs JSON
│       ├── 04_SANDBOX_AND_QUEUE_SCALE.md  # Etapa 4 (v0.6): Redis/ARQ, Postgres TEMPLATE e Firecracker/E2B
│       ├── 05_SEMANTIC_MEMORY_MULTIAGENT.md # Etapa 5 (v0.7): Memória Vetorial e Coordenação Multi-Agente
│       └── 06_GOVERNANCE_SECURITY_METRICS.md # Etapa 6 (v1.0): Orçamento, Dashboard e Hardening Enterprise
├── examples/erp/                          # Exemplos prontos para plugar no ERP
├── scripts/smoke_test_runner.py           # Smoke test direto do Docker SandboxRunner
├── src/codeguard/                         # Código-fonte (schemas, sdk e daemon)
└── tests/                                 # Suíte de testes unitários
```

---

## Instalação e comandos rápidos (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[sdk,daemon,dev]"
ruff check src tests
pytest -q
```

### Comandos do CLI

```powershell
codeguard init                                  # Gera agent-scope.yaml inicial
codeguard validate-config agent-scope.yaml      # Valida o contrato do arquivo
codeguard serve --host 0.0.0.0 --port 8787      # Sobe o daemon de ingestão
codeguard smoke C:\caminho\do\seu-erp         # Valida sandbox + Postgres tmpfs sem custo de LLM
codeguard replay .codeguard\events\<id>.json   # Reexecuta um incidente salvo localmente
```

### Plugar o SDK no ERP FastAPI (4 linhas)

```python
from fastapi import FastAPI
from codeguard.sdk.middleware import CodeGuardMiddleware

app = FastAPI()
app.add_middleware(
    CodeGuardMiddleware,
    redact_fields=["cpf", "cnpj", "senha", "token_acesso"],
)
```

---

## Documentação e Roadmaps

- [Visão do Produto e Comparativo de Mercado](docs/VISION_AND_MARKET.md)
- [Arquitetura Técnica (v0.2)](docs/ARCHITECTURE.md)
- [Benchmark no ERP Piloto (5 Cases)](docs/ERP_BENCHMARK_CASES.md)
- [Roadmap Master e Índice de Etapas Posteriores](docs/ROADMAP.md)

---

## Autor e Licença

Criado e mantido por **Vitor Alberto Boarreto** — [@Boarreto](https://github.com/Boarreto).

Distribuído sob a licença **MIT**. Consulte o arquivo [LICENSE](LICENSE) para mais detalhes.
