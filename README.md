# CodeGuard Agent

> **Guardião autônomo open-source de debug em tempo real com escopo declarativo por módulo.**

O **CodeGuard Agent** é um projeto open-source desenhado para ser a alternativa aberta, *self-hosted* e agnóstica de telemetria/LLM a soluções proprietárias como *Sentry Seer Autofix* e *Datadog Bits Code*.

Em vez de entregar o repositório inteiro para um agente genérico e caro, você designa **agentes especialistas para módulos específicos** do seu código (ex.: `estoque`, `billing`, `pedidos`) através de um contrato declarativo (`agent-scope.yaml`). Cada agente aprende as regras de negócio da sua área, monitora exceções em tempo real, reproduz o bug dentro de uma **sandbox Docker isolada com Postgres efêmero**, valida a correção contra testes unitários e de contrato e prepara um **Pull Request auditável**.

---

## Por que este projeto existe?

1. **Micro-especialização por módulo (Ownership):** Contexto pequeno via AST reduz custo de tokens, evita alucinações e impede que o agente quebre partes não relacionadas do sistema.
2. **Red-before-Green obrigatório:** O agente só pode propor uma correção depois de escrever um teste `pytest` que **falha reproduzindo a mesma exceção original**.
3. **Isolamento real de banco e rede:** A sandbox sobe em rede Docker interna (`internal=True`, sem acesso à internet) junto a um container Postgres em `tmpfs` (memória RAM), aplicando migrations e seed antes de testar.
4. **Agnóstico a provedor de LLM e telemetria:** Suporta qualquer modelo via LiteLLM (Claude, GPT, Gemini, Ollama) e captura erros diretamente via middleware ASGI/FastAPI com sanitização de PII.
5. **Memória evolutiva do domínio:** Cada incidente corrigido salva um invariante aprendido em `.codeguard/memory/<agente>.md`, retroalimentando tanto futuras correções quanto análises proativas de PRs.

---

## Estrutura do repositório

```text
codeguard-agent/
├── docs/
│   ├── VISION_AND_MARKET.md      # Visão completa, pilares e comparativo de mercado
│   ├── ARCHITECTURE.md           # Arquitetura detalhada, fluxos e guardrails
│   └── ERP_BENCHMARK_CASES.md    # Estratégia de validação e 5 cases no ERP piloto
├── examples/erp/
│   ├── agent-scope.yaml          # Contrato de escopo exemplo (módulo Estoque)
│   ├── docker-compose.override.yml
│   └── Dockerfile.erp.example    # Multi-stage para imagem erp-sandbox:test
├── scripts/
│   └── smoke_test_runner.py      # Validação local do Docker SandboxRunner sem custo de LLM
├── src/codeguard/
│   ├── schemas/                  # Contratos Pydantic v2 (config e eventos)
│   ├── sdk/                      # Middleware ASGI leve + sanitizador PII + fingerprint
│   └── daemon/                   # API FastAPI, Cooldown SQLite, AST, Sandbox Docker, Loop LLM e VCS
└── tests/                        # Testes unitários dos guardrails, sanitizador e cooldown
```

---

## Instalação rápida (desenvolvimento local)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[sdk,daemon,dev]"
ruff check src tests
pytest -q
```

### Subir o daemon localmente

```powershell
copy .env.example .env
# Preencha LLM_MODEL, chave da API e CODEGUARD_REPO_PATH no .env
codeguard serve --host 0.0.0.0 --port 8787
```

### Plugar o SDK em uma API FastAPI (4 linhas)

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

## Documentação completa

- [Visão do Produto, Pilares e Comparativo de Mercado](docs/VISION_AND_MARKET.md)
- [Arquitetura Técnica, Sandbox e Guardrails](docs/ARCHITECTURE.md)
- [Estratégia de Validação e Cases no ERP Piloto](docs/ERP_BENCHMARK_CASES.md)

---

## Roadmap

- [x] **v0.1 (Base atual):** Esqueleto Python, contratos Pydantic v2, Middleware ASGI com sanitização PII, Cooldown SQLite, Roteador AST, SandboxRunner (Docker + Postgres `tmpfs`) e Loop Red/Green com LiteLLM.
- [ ] **v0.2:** Integração completa de abertura de PR no GitHub (`PyGithub`), comando `codeguard replay` para depurar incidentes salvos e execução dos 5 cases de benchmark no ERP piloto.
- [ ] **v0.3:** Modo Proativo em PRs (análise estática + geração de testes de borda + *mutation testing* guiado pela memória do módulo).
- [ ] **v0.4:** Suporte multi-linguagem via Tree-sitter (TypeScript/Node, Go) e adaptadores nativos para OpenTelemetry e Sentry Webhooks.

> **Status:** Repositório em fase privada inicial (v0.1 — Python/FastAPI + Postgres). Antes de tornar público, execute checagem de segredos (`gitleaks detect`), escolha uma licença (`MIT` ou `Apache-2.0`) e adicione `CONTRIBUTING.md`.
