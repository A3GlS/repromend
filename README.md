# ReproMend

<p align="center"><img src="docs/assets/repromend.gif" width="640" alt="Animação em pixel art: um bug entra num módulo, o agente reproduz o erro num teste (RED), corrige e passa em lint, unit e contrato (GREEN) e entrega um Pull Request." /></p>

> **Guardião autônomo open-source de debug em tempo real com escopo declarativo por módulo.**

O **ReproMend** é uma alternativa open-source, *self-hosted* e agnóstica de telemetria/LLM a ferramentas proprietárias como *Sentry Seer Autofix* e *Datadog Bits Code*.

Em vez de expor o repositório inteiro para um agente genérico, você designa **agentes especialistas para módulos específicos** do seu código (ex.: `estoque`, `pedidos`, `billing`) por meio de um arquivo declarativo (`agent-scope.yaml`). Cada agente aprende os invariantes da sua área, escuta exceções em tempo real, reproduz o bug em uma **sandbox Docker isolada com Postgres efêmero**, valida a correção contra testes unitários e de contrato e abre um **Pull Request auditável no GitHub**.

---

## Status — v0.2.0, pré-lançamento

O ciclo completo já rodou num incidente real do ERP piloto (Python/FastAPI + PostgreSQL): o SDK capturou o erro, o agente do módulo reproduziu o bug num teste que falhava (RED), a correção passou em lint, reprodução, testes unitários e de contrato na sandbox (GREEN) e o rascunho do PR foi gerado. Na [demo](examples/demo/), o mesmo ciclo abriu um PR real no GitHub, com o teste de regressão e a correção.

Com um modelo de API (Gemini, via LiteLLM), o ciclo rodou de ponta a ponta num projeto de teste com três módulos e um bug em cada: o modelo escreveu o teste de reprodução, a correção passou na sandbox e o rascunho do PR saiu sem intervenção. As primeiras rodadas mostraram que um teste que só chama a função deixa passar uma correção que esconde o erro; desde então o teste precisa conferir o resultado esperado e é recusado sem `assert` nem `pytest.raises`.

Ainda não validado de ponta a ponta: o ciclo com um modelo local (Ollama). No piloto e na demo, as respostas foram dadas no **modo manual**.

O que existe hoje:

- **SDK (`repromend.sdk`):** middleware ASGI que captura exceções não tratadas, redige campos sensíveis e envia o evento ao daemon sem atrasar a aplicação.
- **Daemon (`repromend.daemon`):** `POST /events`, deduplicação por fingerprint com cooldown, histórico em `.repromend/` e acesso por token.
- **Contexto por módulo:** cada agente declara `owner_paths` e `read_only_context` no `agent-scope.yaml`; o modelo recebe o código do módulo (o arquivo do erro sempre primeiro) e só as assinaturas públicas das dependências.
- **Sandbox:** clone no `commit_sha` do incidente, rede Docker `internal=True`, `cap_drop=ALL`, Postgres efêmero em `tmpfs` e limite de tempo por comando.
- **Loop RED/GREEN:** saídas estruturadas (Pydantic) via LiteLLM, reprodução obrigatória, guardrails de escopo e memória de invariantes por módulo.
- **Triagem de falhas externas:** timeout, limite de requisições (HTTP 429), provedor fora do ar, acesso bloqueado e banco inacessível (como um Supabase gratuito pausado) não são tratados como bug: viram um diagnóstico com a ação a tomar, sem modelo, sandbox nem PR.
- **Entrega:** PR no GitHub com o teste de regressão e o patch, ou rascunho local em modo *dry-run*.
- **Alertas:** um aviso por incidente (falha externa, correção pronta, correção que não passou ou erro no ciclo) por webhook, com o texto pronto para mensagem.
- **Painel (`/ui`):** lista de incidentes, ciclo RED/GREEN, saída de cada comando da sandbox, trocas com o modelo e rascunho do PR, atualizado a cada 2 s.

---

## Estrutura do repositório

```text
repromend/
├── LICENSE / CONTRIBUTING.md / SECURITY.md
├── docs/
│   ├── VISION_AND_MARKET.md               # Visão completa e comparativo de mercado
│   ├── ARCHITECTURE.md                    # Arquitetura técnica e fluxo ponta a ponta
│   ├── ERP_BENCHMARK_CASES.md             # Estratégia e 5 cases de benchmark no ERP piloto
│   ├── ROADMAP.md                         # Roadmap Master (Fase Inicial + Índice Posterior)
│   └── roadmaps/
│       ├── 01_PROACTIVE_PR_MODE.md        # Etapa 1 (v0.3): Modo Proativo em PRs e Mutation Testing
│       ├── 02_MULTILANG_TREESITTER.md     # Etapa 2 (v0.4): Multi-linguagem com Tree-sitter
│       ├── 03_OBSERVABILITY_ADAPTERS.md   # Etapa 3 (v0.5): OTel, Sentry, Loki e Logs JSON
│       ├── 04_SANDBOX_AND_QUEUE_SCALE.md  # Etapa 4 (v0.6): Redis/ARQ, Postgres TEMPLATE e Firecracker/E2B
│       ├── 05_SEMANTIC_MEMORY_MULTIAGENT.md # Etapa 5 (v0.7): Memória Vetorial e Coordenação Multi-Agente
│       └── 06_GOVERNANCE_SECURITY_METRICS.md # Etapa 6 (v1.0): Orçamento, Dashboard e Hardening Enterprise
├── examples/demo/                         # Demo: API de estoque com bug proposital
├── examples/erp/                          # Exemplos prontos para plugar no ERP
├── scripts/smoke_test_runner.py           # Smoke test direto do Docker SandboxRunner
├── src/repromend/                         # Código-fonte (schemas, sdk e daemon)
└── tests/                                 # Suíte de testes unitários
```

---

## Experimente em 5 minutos

A pasta [`examples/demo`](examples/demo) traz uma API de estoque com um bug proposital (divisão por zero ao consultar a cobertura de um produto sem vendas), um agente para o módulo de estoque e testes de contrato com o módulo vizinho. O [passo a passo](examples/demo/README.md) sobe o daemon e a API, dispara o erro e mostra o ciclo RED/GREEN no painel até o rascunho do PR. Dá para rodar sem nenhum modelo: no modo manual, a demo traz as respostas prontas.

## Começando (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[sdk,daemon,dev]"
pytest -q
```

### 1. Declare os agentes

```powershell
repromend init                                # gera um agent-scope.yaml inicial
repromend validate-config --path agent-scope.yaml  # valida o arquivo
repromend smoke C:\caminho\do\seu-app        # testa sandbox + Postgres sem chamar o modelo
```

Veja um exemplo completo em [`examples/erp/agent-scope.yaml`](examples/erp/agent-scope.yaml).

Cada agente aceita `guidance`: regras do projeto que vão para o prompt do teste e do patch (até 30, de até 400 caracteres). Vale pôr ali as regras que já foram quebradas uma vez; [`docs/LICOES.md`](docs/LICOES.md) explica de onde vem o checklist que todo agente já recebe.

### 2. Escolha o modelo

O ReproMend fala com o modelo pelo [LiteLLM](https://docs.litellm.ai/docs/providers), então serve qualquer provedor que ele suporte. Defina antes de subir o daemon:

| Onde roda o modelo | Variáveis |
| :--- | :--- |
| API (Anthropic, OpenAI, Gemini…) | `LLM_MODEL=anthropic/claude-sonnet-5-5` e a chave do provedor (`ANTHROPIC_API_KEY`, …) |
| Ollama em outra máquina da rede | `LLM_MODEL=ollama_chat/<modelo>` e `LLM_API_BASE=http://<ip>:11434` |
| Sem modelo (modo manual) | `LLM_MODEL=manual/<nome>`: cada pedido vira um arquivo `.prompt.md` em `.repromend/llm/<evento>/` e o daemon espera o `.response.json` ao lado |

Modelos pequenos costumam errar o formato das respostas estruturadas; prefira um modelo forte em código.

Se o provedor responder que está sobrecarregado (503), com limite por minuto (429) ou com falha interna (500), o daemon espera e tenta de novo: 10 s, 30 s e 90 s (`REPROMEND_LLM_RETRIES`, `REPROMEND_LLM_RETRY_WAIT_SECONDS`). Cada nova tentativa aparece na linha do tempo do incidente.

### 3. Suba o daemon e abra o painel

```powershell
$env:REPROMEND_REPO_PATH = "C:\caminho\do\seu-app"
repromend serve                               # 127.0.0.1:8787, painel em http://127.0.0.1:8787/ui
```

Por padrão o daemon escuta só em `127.0.0.1` e, sem token, só atende a própria máquina. Para aceitar eventos de outro host ou container, defina um token (mínimo 16 caracteres) no daemon e na aplicação:

```powershell
$env:REPROMEND_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
repromend serve --host 0.0.0.0                # recusa subir em 0.0.0.0 sem REPROMEND_TOKEN
```

Com token, o painel pede o valor uma vez por aba.

O painel tem duas abas:

- **Incidentes:** cada erro com a linha do tempo do ciclo RED/GREEN. O item "Atividade ao vivo" mostra o último passo de cada incidente.
- **Conexões:** o modelo (LLM), o GitHub e os alertas, cada um com um botão de teste, e o passo a passo para plugar o SDK na sua aplicação, com o aviso de quando o último evento chegou.

No topo fica a faixa de status, sempre visível: daemon no ar, ciclos rodando e na fila, Docker, modelo, PRs, alertas e últimos eventos.

O que você salva em Conexões vale mais que as variáveis de ambiente. Fica em `settings.json`, na pasta de estado (`REPROMEND_STATE_DIR`), fora do repositório e do Git. As chaves nunca voltam para o navegador; o painel mostra só os 4 últimos caracteres.

### 4. Plugue o SDK na aplicação (FastAPI/ASGI)

O pacote ainda não está no PyPI. Instale o SDK a partir da pasta do ReproMend, no mesmo ambiente Python que roda a aplicação:

```powershell
pip install "C:\caminho\do\repromend[sdk]"
```

```python
from fastapi import FastAPI
from repromend.sdk.middleware import ReproMendMiddleware

app = FastAPI()
app.add_middleware(
    ReproMendMiddleware,
    redact_fields=["cpf", "cnpj", "senha", "token_acesso"],
)
```

O middleware só age com `REPROMEND_ENABLED=true` e lê `REPROMEND_DAEMON_URL`, `REPROMEND_TOKEN` e `REPROMEND_COMMIT_SHA` do ambiente. Use em desenvolvimento ou *staging*: o evento leva o stack trace e a requisição (já redigida).

### 5. Falhas de terceiros e alertas

Antes de acionar um agente, o daemon faz uma triagem. Se o erro vem de um serviço de terceiros, não há o que corrigir no código: o incidente fica como **externo** no painel, com o diagnóstico e o que fazer, e nenhum modelo, sandbox ou PR é usado. As regras prontas reconhecem:

- timeout e conexão recusada ou sem DNS (`httpx`, `requests`, `aiohttp`);
- respostas HTTP 429 (limite de requisições), 401/403 (acesso recusado) e 500/502/503/504;
- banco inacessível (`psycopg`, `asyncpg`, SQLAlchemy), com orientação específica para o Supabase, que pausa projetos gratuitos sem uso.

Declare os seus serviços no `agent-scope.yaml` para dar nome a eles e dizer o que fazer:

```yaml
external_services:
  - name: "API do painel do recebedor"
    hosts: ["*.recebedor.com.br"]          # com só hosts, vale para timeout, 429, 5xx...
    action: "Ligar para o suporte do recebedor e pedir a liberação do acesso."
  - name: "Recebedor (cota diária)"
    message_contains: ["limite diário"]     # ou exception_types: ["httpx.ReadTimeout"]
    action: "Pedir aumento da cota ao suporte."
```

A triagem roda antes da escolha do agente: uma falha externa no cliente HTTP ou na sessão do banco é avisada mesmo que nenhum agente cuide daquele arquivo. Cada serviço gera um aviso por cooldown, por mais vezes que a falha se repita.

Para receber os avisos, aponte `REPROMEND_ALERT_WEBHOOK_URL` para um receptor (n8n, Make, Zapier ou um sistema seu, que podem repassar para WhatsApp, Telegram ou e-mail). O daemon faz um `POST` com JSON a cada desfecho: `external`, `fixed`, `not_fixed` ou `error`. O campo `text` já vem pronto para mensagem, `action` diz o que fazer e `panel_url` abre o incidente (com `REPROMEND_PUBLIC_URL`). Com `REPROMEND_ALERT_TOKEN`, o pedido leva `Authorization: Bearer <token>`. Para conferir o receptor:

```powershell
repromend alert-test
```

### Outros comandos

```powershell
repromend replay .repromend\events\<id>.json   # reexecuta um incidente salvo (respeita a triagem; --skip-triage ignora)
```

Rodar o mesmo incidente de novo com PR real não falha mais por "branch já existe": se o PR dele ainda está aberto e só mexe em arquivos que a correção nova também traz, ele recebe os commits novos. Senão (PR fechado, mergeado ou com outros arquivos), sai um PR novo numa branch com sufixo (`-2`, `-3`...), e o PR antigo que ainda estava aberto ganha um comentário apontando o novo.

Todas as variáveis estão em [`.env.example`](.env.example).

---

## Segurança

- O daemon recebe stack traces e mostra código no painel: mantenha-o em `127.0.0.1` ou protegido por `REPROMEND_TOKEN`, numa rede confiável.
- O código do módulo afetado vai para o modelo que você configurar. Se o código não pode sair da sua rede, use um modelo local (Ollama) ou o modo manual.
- Nenhuma correção é aplicada sozinha: tudo chega como Pull Request para revisão humana.
- URLs nas mensagens de erro saem do SDK sem query string nem usuário e senha (onde costumam ficar chaves de API). Os alertas levam a mensagem do erro e o local, nunca o corpo da requisição.
- Os dados do erro vêm de quem usou a aplicação e podem tentar manipular o modelo. Eles chegam ao prompt marcados como dado externo (com marcadores que o atacante não consegue adivinhar), sem cabeçalhos e com o corpo cortado. Texto com cara de instrução vira um aviso no PR, pedindo revisão redobrada. No PR, o que veio do erro ou do modelo não vira link, imagem nem menção.
- Antes de sair no alerta, e-mail, CPF, CNPJ, cartão, telefone e IP viram marcadores (`[email]`, `[cpf]`...). `REPROMEND_ALERT_DETAIL=minimal` tira a mensagem do erro do alerta; `full` desliga o mascaramento.
- Na sandbox, nada roda como root: a aplicação usa o seu usuário, e o Postgres, o usuário `postgres`. Os dois containers rodam sem capabilities e com `no-new-privileges`.

Mais detalhes e como reportar falhas em [SECURITY.md](SECURITY.md).

## Limitações conhecidas

- Só Python, com aplicações ASGI (FastAPI/Starlette) e testes em `pytest`.
- O contexto enviado ao modelo é lido da cópia de trabalho do repositório, não do `commit_sha` do incidente; a sandbox, sim, roda no commit do incidente.
- Os ciclos de correção rodam um de cada vez (`REPROMEND_MAX_CONCURRENT_JOBS`, padrão 1), sem fila externa. Se o daemon reiniciar, ele retoma do começo os incidentes das últimas 24 h que ficaram sem desfecho (`REPROMEND_RESUME_ON_START`, `REPROMEND_RESUME_MAX_AGE_HOURS`). Um ciclo interrompido no meio pode, então, chamar o modelo de novo. Depois de duas interrupções no mesmo incidente, ele desiste e marca erro.
- A prova do RED lê a saída do pytest e ignora o que o teste imprime. Mesmo assim, o teste roda na sandbox e, de propósito, consegue forjar essa saída: quem fecha essa porta é a revisão humana do PR.
- A proteção contra *prompt injection* reduz o risco, mas não o elimina: um patch influenciado por dados da requisição só é barrado na revisão humana do PR.
- O mascaramento de dados pessoais reconhece formatos comuns (principalmente brasileiros). Nomes e endereços passam: para não arriscar, use `REPROMEND_ALERT_DETAIL=minimal`.

---

## Documentação e Roadmaps

- [Visão do Produto e Comparativo de Mercado](docs/VISION_AND_MARKET.md)
- [Arquitetura Técnica (v0.2)](docs/ARCHITECTURE.md)
- [Benchmark no ERP Piloto (5 Cases)](docs/ERP_BENCHMARK_CASES.md)
- [Padrões de bug que o agente confere: checklist e regras por projeto](docs/LICOES.md)
- [Roadmap Master e Índice de Etapas Posteriores](docs/ROADMAP.md)

---

## Autor e Licença

Criado e mantido por **Vitor Alberto Boarreto** — [@Boarreto](https://github.com/Boarreto).

Distribuído sob a licença **MIT**. Consulte o arquivo [LICENSE](LICENSE) para mais detalhes.
