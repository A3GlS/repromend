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

---

## 5. Por que Começar por Python (v0.1)

- **AST nativa (`ast`):** mapeamento de classes, funções, assinaturas e imports sem dependências pesadas no MVP.
- **Captura cirúrgica de runtime:** Middleware ASGI puro em FastAPI/Starlette captura stack trace e contexto HTTP sanitizado sem depender de plataformas pagas.
- **Feedback sub-segundo:** `ruff` + `pytest` dentro de containers pré-construídos permitem iterar correções em poucos segundos.
- **Contratos tipados:** Pydantic v2 força o LLM a respeitar schemas rígidos em cada fase da máquina de estados.
