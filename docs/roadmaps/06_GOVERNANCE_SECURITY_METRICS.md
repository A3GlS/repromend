# Roadmap Etapa 6 (v1.0.0) — Governança, Orçamento, Métricas e Hardening Enterprise

## 1. Objetivo
Preparar o **CodeGuard Agent** para uso contínuo em produção por equipes reais, com controle previsível de custos de LLM, observabilidade completa do próprio agente, defesa ativa contra *prompt injection* e empacotamento oficial v1.0.

---

## 2. Pré-requisitos
- Etapas 1 a 5 estabilizadas (ou ativáveis via feature flags).

---

## 3. Escopo Técnico e Arquitetura

### 3.1 Controle de Orçamento e Rate Limiting (`daemon/governance/budget.py`)
- Contabilização exata de tokens e custo USD via callbacks do LiteLLM por incidente, por agente e por mês.
- Circuit breaker automático: pausa o agente se o gasto diário/mensal atingir o teto definido em `agent-scope.yaml` ou se a taxa de falha consecutiva ultrapassar o limite.

### 3.2 Hardening contra Prompt Injection e Segurança de Supply Chain
- Camada de detecção/isolamento de payloads de usuário: delimitação criptográfica/estrutural de dados não confiáveis vindos de `request.body`, `headers` e `exception_message`.
- Política estrita de AST diff check antes do PR: bloquear automaticamente patches que adicionem `eval`, `exec`, `subprocess`, `os.system`, novas dependências não aprovadas ou desabilitem autenticações/validações (`# noqa`, `pytest.mark.skip`).
- Scanner de segredos integrado antes de qualquer commit automático (garantindo que nenhum segredo vaze no teste de regressão).

### 3.3 Dashboard e Métricas do Agente (`daemon/metrics/` + UI leve)
- Endpoint `/metrics` no formato Prometheus + painel web leve (opcional) exibindo:
  - Taxa de reprodução bem-sucedida (Red Phase success rate);
  - Taxa de correção verde (Green Phase success rate);
  - Taxa de PRs mergeados vs. fechados por humanos;
  - Custo médio por PR aceito e tempo médio até PR (MTTP).

---

## 4. Plano de Entregas (Checklist)

- [ ] **6.1 Orçamento e Circuit Breaker:** Implementar limites `max_cost_per_incident_usd` e `max_monthly_cost_usd` persistidos em banco.
- [ ] **6.2 Validador Semântico de Segurança de Diff:** Criar analisador AST pós-patch que bloqueia chamadas perigosas (`eval`, `subprocess`, remoção de decorators de auth, `pytest.mark.skip`).
- [ ] **6.3 Trilha de Auditoria Imutável:** Registrar cada decisão do agente (prompts sanitizados, diffs tentados, outputs da sandbox, custo) para auditoria técnica.
- [ ] **6.4 Exportador Prometheus + Dashboard:** Expor métricas operacionais e criar dashboard Grafana pronto em `examples/observability/`.
- [ ] **6.5 Release v1.0.0 & Publicação:** Publicar pacotes oficiais no PyPI (`codeguard-agent`) e Docker Hub / GHCR, com documentação versionada e CI/CD completo no GitHub Actions.

---

## 5. Riscos e Mitigações
- **Custo imprevisível com modelos frontier:** Suportar roteamento híbrido de modelos (modelo barato/rápido para triagem e reprodução; modelo mais forte apenas se a tentativa 1 falhar).
- **Complexidade operacional excessiva:** Manter a experiência *zero-config* para uso local — dashboard, Redis e Prometheus devem ser 100% opt-in.

---

## 6. Critérios de Pronto (Definition of Done)
- [ ] Tentativa simulada de *prompt injection* via payload HTTP malicioso (ex.: pedindo para executar comando shell ou modificar `auth`) é neutralizada pelo validador de diff e pela sandbox sem rede.
- [ ] Circuit breaker interrompe execuções exatamente ao atingir o orçamento configurado.
- [ ] Pacote publicado e instalável via `pip install codeguard-agent` com imagem Docker oficial assinada.
