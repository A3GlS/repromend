# Roadmap Etapa 1 (v0.3.0) — Modo Proativo em PRs e Prevenção de Bugs

## 1. Objetivo
Transformar o agente de um respondedor reativo de incidentes em um **guardião preventivo**: sempre que um Pull Request alterar arquivos dentro de `owner_paths`, o agente estuda o diff usando a memória de bugs passados do módulo, gera testes de casos de borda (*edge cases*) e roda *mutation testing* seletivo para encontrar falhas antes do merge em produção.

---

## 2. Pré-requisitos
- Fase inicial (v0.2.0) validada nos 5 cases do ERP piloto.
- Memória `.repromend/memory/<agente>.md` acumulando invariantes reais.

---

## 3. Escopo Técnico e Arquitetura

### Novos módulos previstos
- `src/repromend/daemon/proactive/pr_analyzer.py`: recebe eventos de PR (GitHub Webhook `pull_request` ou execução via GitHub Action), extrai o diff restrito ao módulo e cruza com a memória do agente.
- `src/repromend/daemon/proactive/edge_case_gen.py`: gera novos testes `pytest` focados em valores limítrofes (`None`, zero, negativos, `Decimal`, datas limite, concorrência).
- `src/repromend/daemon/proactive/mutation_runner.py`: executa `mutmut` (ou `cosmic-ray`) apenas nos arquivos alterados no PR dentro da `SandboxRunner` e identifica mutantes sobreviventes críticos.
- `src/repromend/daemon/vcs/pr_commenter.py`: publica revisão estruturada diretamente no PR (ou abre um sub-PR com testes de cobertura adicional).

### Extensão no `agent-scope.yaml`
```yaml
proactive:
  enabled: true
  trigger_on_pr: true
  run_mutation_testing: true
  max_edge_tests_per_pr: 5
  fail_check_on_bug_found: false
```

---

## 4. Plano de Entregas (Checklist)

- [ ] **1.1 Ingestão de Pull Requests:** Criar endpoint `POST /webhooks/github` com verificação de assinatura HMAC (`X-Hub-Signature-256`) e comando CLI `repromend audit-pr --base main --head HEAD`.
- [ ] **1.2 Analisador de Diff + Memória:** Construir prompt estruturado que recebe `git diff` + arquivos do escopo + `.repromend/memory/<agente>.md` e identifica violações de invariantes conhecidos.
- [ ] **1.3 Gerador de Testes de Borda validados na Sandbox:** Gerar testes candidatos e descartar automaticamente qualquer teste que falhe por erro de sintaxe ou setup inválido (só reportar bugs provados em execução real).
- [ ] **1.4 Mutation Testing Cirúrgico:** Rodar mutações apenas nas linhas tocadas pelo PR com limite rígido de tempo (`timeout_seconds`) e ranquear mutantes sobreviventes por criticidade.
- [ ] **1.5 GitHub Action Oficial (`repromend-proactive.yml`):** Empacotar a execução proativa como workflow reutilizável para que qualquer projeto Python plugue em 10 linhas de YAML.

---

## 5. Riscos e Mitigações
- **Falsos positivos gerando fadiga de revisão:** Só comentar no PR quando um teste executável na sandbox comprovar quebra de invariante ou falha de borda real.
- **Tempo de CI alto por mutation testing:** Limitar mutações estritamente às funções alteradas no diff (`git diff`) com teto de mutantes por execução.

---

## 6. Critérios de Pronto (Definition of Done)
- [ ] Ao abrir um PR no ERP reintroduzindo uma variação de um bug já registrado na memória do módulo de Estoque, o agente detecta automaticamente e posta o teste falhando no PR.
- [ ] Taxa de falsos positivos abaixo de 10% em uma bateria de 10 PRs sintéticos.
- [ ] Tempo médio de execução por PR abaixo de 3 minutos.
