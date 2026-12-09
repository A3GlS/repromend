# Visão do Produto e Análise de Mercado

## 1. A Ideia Central

Construir um **agente open-source de debug em tempo real com propriedade declarativa por módulo**. Em vez de um assistente genérico que só atua quando acionado manualmente sobre o repositório inteiro, o desenvolvedor designa agentes específicos para cada fatia crítica do sistema (ex.: Estoque, Pedidos, Financeiro).

Cada agente opera em um ciclo contínuo de aprendizado e manutenção:
1. **Conhece profundamente sua área:** lê o código do módulo via AST, conhece as assinaturas das fronteiras externas e mantém uma memória persistente de invariantes e incidentes passados.
2. **Modo Proativo (Prevenção):** ao receber commits ou Pull Requests tocando na sua pasta, estuda possíveis bugs, gera testes de borda (*edge cases*) e identifica lacunas de cobertura antes do deploy.
3. **Modo Reativo (Tempo Real em Produção/Staging):** escuta eventos de erro em runtime, reproduz o bug em ambiente isolado com banco real, encontra a correção sem quebrar contratos vizinhos e entrega um Pull Request pronto e comprovado.

---

## 2. Os 3 Gargalos que Definem a Adoção Open-Source

| Gargalo | Risco | Como o CodeGuard resolve |
| :--- | :--- | :--- |
| **Autonomia vs. Confiança** | Nenhum time confia em *auto-merge* direto em produção. | **Human-in-the-Loop por padrão (`auto_merge: false`):** o agente entrega o PR provado (stack trace + teste de regressão + patch + validação verde). |
| **Efeito Dominó entre Módulos** | Corrigir `estoque` pode quebrar uma expectativa de `pedidos`. | **Testes de Contrato obrigatórios:** cada agente declara `read_only_context` e `test_commands.contract` validados na sandbox antes do PR. |
| **Custo e Ruído em Rajadas** | Um bug gerando 5.000 erros/minuto explodiria a fatura de LLM. | **Fingerprinting + Cooldown:** hash determinístico (`exceção:arquivo:função`) deduplicado em SQLite com janela configurável. |

---

## 3. Comparativo com o Ecossistema Existente

| Projeto | Modelo | Foco principal | Reage a erros em produção | Gera código / PR | Escopo fixo por módulo + memória contínua |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Sentry Seer / Autofix** | Proprietário (SaaS) | RCA e correção de erros em produção | Sim (stack traces, traces e logs) | Sim (abre PR e itera no CI) | Parcial (por projeto/serviço, preso ao SaaS) |
| **Datadog Bits AI / Bits Code** | Proprietário (SaaS) | Investigação SRE e remediação de código | Sim (alertas, APM e logs) | Sim (cria testes unitários e PR) | Parcial (governança por serviço/monitor) |
| **HolmesGPT (CNCF)** | Open-source | AI SRE para investigar incidentes | Sim (K8s, cloud, logs e bancos) | Não (para no diagnóstico) | Não |
| **IncidentFox** | Open-source | Investigação automatizada de incidentes | Sim (correlaciona alertas e logs) | Não (para no diagnóstico) | Não |
| **OpenHands / SWE-agent** | Open-source | Agentes autônomos de engenharia | Não nativamente (disparo por Issue) | Sim (edita repo e roda testes) | Não (*stateless*, opera por tarefa pontual) |
| **Qodo-Cover** | Open-source | Geração de testes e cobertura | Não | Sim (gera e valida testes) | Não (roda sob demanda) |
| **CodeGuard Agent** | **Open-source** | **Guardião autônomo por fatia de código** | **Sim (middleware/webhook agnóstico)** | **Sim (reproduz + corrige + PR)** | **Sim (pilar central do projeto)** |

---

## 4. Onde Está o Diferencial Real

O mercado open-source hoje é fragmentado: quem monitora produção (HolmesGPT, IncidentFox) não corrige código, e quem corrige código (OpenHands, SWE-agent) não vigia módulos em tempo real nem acumula memória de domínio. Já quem fecha o ciclo completo (Sentry Seer, Datadog Bits Code) é proprietário, caro e gera *vendor lock-in*.

O posicionamento claro do **CodeGuard Agent** é:
> **"O Sentry Autofix / Datadog Bits Code open-source, self-hosted e agnóstico, estruturado como Code Owners autônomos por módulo."**

> **Atualização (2026-12-09):** a pesquisa da seção 5 mostra que o ciclo "erro em produção vira PR" já tem vários projetos open-source pequenos. O diferencial deixa de ser "fechar o ciclo" e passa a ser **como** ele é fechado: escopo declarativo por módulo, reprodução obrigatória e validação em sandbox com banco real.

---

## 5. Pesquisa no GitHub (2026-12-09)

Busca por projetos que transformam erros de produção em correções. Estrelas e datas são as daquele dia; as descrições são as dos próprios READMEs (nenhum projeto foi executado).

### 5.1 Os mais próximos

| Projeto | Licença / pilha | O que faz | Diferença para o CodeGuard |
| :--- | :--- | :--- | :--- |
| **superloglabs/superlog** (1,5k★, YC) | Apache-2.0, TypeScript | Observabilidade OpenTelemetry (traces, logs, métricas), agrupa sinais em incidentes e investiga com agentes | Na edição open-source, o agente padrão só grava um resumo local do incidente. Não reproduz, não corrige e o README não fala em PR. |
| **tripledownab/condux** (0★) | FSL (código aberto, não open-source); servidor .NET, SDKs Apache-2.0 | Monitor de erros que aceita o SDK do Sentry (troca só o DSN) e OTLP; o "Conductor" abre PR em rascunho a partir de um contexto recortado pelo stack trace | O mais próximo como produto. Não roda testes antes do PR; verifica depois do merge, resolvendo o incidente quando o erro para de acontecer. |
| **geethatigulla/incident-autopilot** (0★) | Python, FastAPI | Middleware manda a exceção por webhook; agentes de triagem, investigação, duas correções concorrentes (defensiva e permissiva), verificador com pytest e PR; painel ao vivo por SSE | O mais próximo na arquitetura. A "sandbox" é uma pasta temporária, não container: roda com os privilégios do orquestrador. Sem reprodução obrigatória, sem banco efêmero, sem escopo por módulo. |
| **abgaryanharutyun/autofix-agent** (0★) | Python, Google ADK, FastAPI | Webhook do Sentry ou Datadog vira ticket no Linear; o Claude corrige e abre PR | O arquivo corrigido é commitado sem rodar testes. |
| **ZubairZ2/airbrake-autofix-agent** (0★) | Ruby | Erros do Airbrake são investigados pelo Claude e separados em `fixable_by_ai` e `needs_human`; só o primeiro grupo vira PR | Não executa testes. A causa raiz precisa citar frames reais do backtrace. |
| **MustafaAhmed007/Self-Healing-DevOps-Agent** | Python | Issue do GitHub passa por reprodução, patch limitado, política, segurança, verificação e PR | Parte de issue, não de erro em tempo de execução. É uma arquitetura de referência. |
| **CodeTelemetry/self-healing-agent** | TypeScript, AWS CDK | Alarmes do CloudWatch disparam o Claude Code na nuvem, que abre PR | Preso à AWS. |
| **SWE-agent** (21k★) | Python | Issue vira correção, com o modelo escolhido | Agente genérico; não escuta erros de produção. |
| **keephq/keep** (12,6k★) | Python | Plataforma de gestão de alertas (AIOps) | Não mexe em código. |

Comerciais, já na seção 3: Sentry Seer Autofix, Datadog Bits e GitHub Copilot Autofix.

### 5.2 O que só o CodeGuard tem (entre os encontrados)

1. **Escopo declarativo por módulo** com guardrails aplicados no código, não só no prompt: `owner_paths`, `read_only_context` e limite de arquivos.
2. **Reprodução obrigatória:** sem um teste que falhe com a mesma exceção, nada é corrigido.
3. **Sandbox em container:** rede interna, `cap_drop=ALL`, Postgres efêmero em tmpfs e os testes de contrato reais do projeto.
4. **Memória de invariantes por módulo.**
5. **Agnóstico de modelo:** LiteLLM, Ollama remoto (`LLM_API_BASE`) e modo manual.

### 5.3 Ideias que valem trazer

| Origem | Ideia | Onde encaixa |
| :--- | :--- | :--- |
| Condux | Aceitar o formato de envio do SDK do Sentry: adoção trocando só o DSN, sem instalar o middleware | Etapa 3 (adaptadores de observabilidade) |
| Condux | Verificação depois do merge: o incidente só é resolvido quando o erro para de acontecer por uma janela configurada | Etapa 6 (métricas) |
| Condux | Custo por execução medido pelos tokens, com teto mensal | Etapa 6 (orçamento) |
| airbrake-autofix-agent | Triagem `fixable_by_ai` / `needs_human` e recusa de causa que não cite o backtrace | Antes da fase RED |
| airbrake-autofix-agent | Arquivo de regras contra "band-aid" (`&.`, engolir exceção, valor padrão silencioso) incluído no prompt | Prompt da fase GREEN |
| incident-autopilot | Duas correções concorrentes (defensiva e permissiva); fica a primeira que passar | Fase GREEN |

### 5.4 Limites desta pesquisa

- A API de busca do GitHub limitou as consultas depois de 9 buscas; pode haver projetos que não apareceram.
- As afirmações da tabela 5.1 são as dos READMEs de cada projeto; nada foi instalado nem testado.
