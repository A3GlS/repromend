# Demo: um bug proposital para o ReproMend corrigir

Uma API pequena de estoque (FastAPI, sem banco) com um bug de verdade: ao cadastrar um produto novo e consultar a cobertura dele, a API responde 500 com `ZeroDivisionError`, porque o produto ainda não tem vendas.

O agente `inventory-guardian` cuida só de `app/inventory/**`. O módulo `app/orders` usa a cobertura do estoque e tem testes de contrato: a correção não pode quebrá-lo.

```text
app/
├── inventory/     # escopo do agente (o bug está em service.py)
├── orders/        # vizinho: depende de coverage_days devolver um número
└── money.py       # contexto só leitura
tests/
├── unit/          # testes do estoque
├── contract/      # contrato estoque <-> pedidos
└── regressions/   # onde o agente grava o teste de reprodução
```

## Rodando (PowerShell, a partir da raiz do ReproMend)

Pré-requisitos: Docker rodando e o ReproMend instalado e com o `.venv` ativo (passo 1 de "Começando" no [README principal](../../README.md)). Cada terminal novo precisa do `.\.venv\Scripts\Activate.ps1` rodado na raiz do ReproMend.

**1. Crie o repositório da demo** (o ReproMend clona o repositório no commit do incidente, então a demo precisa ser um repositório git próprio):

```powershell
python examples\demo\prepare.py $env:TEMP\repromend-demo
docker build -f $env:TEMP\repromend-demo\Dockerfile.sandbox -t repromend-demo-sandbox:dev $env:TEMP\repromend-demo
repromend smoke $env:TEMP\repromend-demo     # lint, unit e contrato verdes na sandbox
```

**2. Suba o daemon** (num terminal) com o modelo que quiser; veja "Escolha o modelo" no README principal. Sem modelo, use o modo manual:

```powershell
$env:REPROMEND_REPO_PATH = "$env:TEMP\repromend-demo"
$env:REPROMEND_STATE_DIR = "$env:TEMP\repromend-demo\.repromend"
$env:LLM_MODEL = "manual/demo"
$env:REPROMEND_PR_DRY_RUN = "true"
repromend serve
```

**3. Suba a API da demo** (noutro terminal, aberto na raiz do ReproMend), com o SDK ligado:

```powershell
.\.venv\Scripts\Activate.ps1
cd $env:TEMP\repromend-demo
$env:REPROMEND_ENABLED = "true"
$env:REPROMEND_DAEMON_URL = "http://127.0.0.1:8787/events"
$env:REPROMEND_COMMIT_SHA = git rev-parse HEAD
python -m uvicorn app.main:app --port 8010
```

**4. Dispare o bug** (num terceiro terminal):

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8010/products -ContentType application/json -Body '{"sku":"LINHA-ROSA","name":"Linha rosa","stock":80}'
Invoke-RestMethod http://127.0.0.1:8010/products/LINHA-ROSA/coverage   # 500
```

**5. Acompanhe em http://127.0.0.1:8787/ui.** O incidente aparece, o agente monta o contexto do módulo e pede ao modelo um teste que reproduza o erro (RED), depois a correção, que só passa se lint, reprodução, unit e contrato ficarem verdes (GREEN). No modo manual, o ciclo para à espera das respostas: siga "No modo manual", abaixo. No fim, o rascunho do PR fica em `$env:TEMP\repromend-demo\.repromend\pr_drafts\` e o invariante aprendido em `$env:TEMP\repromend-demo\.repromend\memory\inventory-guardian.md`.

**6. Dispare uma falha de terceiros:**

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8010/customers/sync   # 500
```

O módulo de clientes chama a "API do painel do recebedor" num endereço fictício, então a chamada sempre falha. O incidente aparece como **externo**: o agente não é acionado e o painel mostra o diagnóstico e a ação declarada em `external_services` no `agent-scope.yaml`. Repetir a chamada não gera outro incidente enquanto durar o cooldown.

Para receber os avisos, defina `REPROMEND_ALERT_WEBHOOK_URL` (e, se quiser, `REPROMEND_ALERT_TOKEN`) antes de `repromend serve` e confira com `repromend alert-test`.

### No modo manual

Cada pedido ao modelo vira um arquivo `NN-<Schema>.prompt.md` em `$env:TEMP\repromend-demo\.repromend\llm\<id do evento>\` (o terminal do daemon mostra o caminho), e o daemon espera o `NN-<Schema>.response.json` ao lado. Você pode responder à mão, colar a pergunta num chat, ou usar as respostas prontas desta pasta, que resolvem o bug. Rode a partir da raiz do ReproMend:

```powershell
$llm = Get-ChildItem "$env:TEMP\repromend-demo\.repromend\llm" | Select-Object -First 1
Copy-Item examples\demo\manual-answers\01-ReproTestProposal.response.json $llm.FullName   # RED
# espere o 02-PatchProposal.prompt.md aparecer, então:
Copy-Item examples\demo\manual-answers\02-PatchProposal.response.json $llm.FullName      # GREEN
```

Para repetir a demo, pare o daemon, apague a pasta e rode tudo de novo: o estado do daemon (incluindo o cooldown, que ignora o mesmo erro por 5 minutos) fica em `.repromend` dentro dela. As respostas prontas valem para o código da demo como está; se você mudar `app/inventory`, escreva as suas.
