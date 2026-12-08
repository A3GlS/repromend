# Roadmap Etapa 4 (v0.6.0) — Escala de Fila, Banco e Sandbox

## 1. Objetivo
Superar os limites de um daemon single-process (`BackgroundTasks` + SQLite + clone frio de banco) para suportar times em produção com dezenas de módulos, múltiplos incidentes simultâneos e tempos de ciclo abaixo de 15 segundos.

---

## 2. Pré-requisitos
- Fluxo de `SandboxRunner` e `api.py` estabilizado na v0.2–v0.5.

---

## 3. Escopo Técnico e Arquitetura

### 3.1 Fila distribuída e controle de concorrência (`daemon/queue/`)
- Substituir `BackgroundTasks` por **Redis + ARQ** (mantendo SQLite/in-process como fallback para modo dev local).
- Lock por `agent_name` para impedir dois workers editando/avaliando o mesmo módulo simultaneamente em rajadas de erros distintos.
- Dead-letter queue (DLQ) e retentativas com *exponential backoff* para falhas transitórias de API de LLM.

### 3.2 Banco Postgres ultrarrápido (`CREATE DATABASE ... TEMPLATE`)
- Modo `postgres.strategy: "template"` além do `tmpfs`:
  - Um container Postgres persistente de teste mantém um banco `erp_mock_template` já migrado e populado.
  - A cada iteração Red/Green, o runner executa `CREATE DATABASE cg_run_<id> TEMPLATE erp_mock_template` (< 300 ms) e `DROP DATABASE` no teardown — eliminando segundos de `alembic upgrade` e `seed` em cada tentativa do loop.

### 3.3 Backends plugáveis de Sandbox (`daemon/sandbox/backends/`)
- Interface `SandboxBackend` com implementações:
  - `docker_backend.py` (atual, aprimorado com cache de git worktrees)
  - `e2b_backend.py` (microVMs gerenciadas em nuvem para times sem Docker Socket)
  - `firecracker_backend.py` / `gvisor` (isolamento forte em nível de kernel para ambientes multi-tenant ou código não confiável)

---

## 4. Plano de Entregas (Checklist)

- [ ] **4.1 Abstração `JobQueue`:** Implementar driver local e driver Redis/ARQ com concorrência limitada por agente.
- [ ] **4.2 Estratégia Postgres `TEMPLATE`:** Implementar provisionador de banco template com invalidação automática quando o hash das migrations mudar.
- [ ] **4.3 Git Worktree Cache:** Trocar `git clone` completo por `git worktree` a partir de um bare repo em cache, cortando I/O em repositórios grandes.
- [ ] **4.4 Interface `SandboxBackend` + Driver E2B/gVisor:** Permitir escolher o nível de isolamento diretamente no `agent-scope.yaml`.
- [ ] **4.5 Benchmark de performance:** Comparar latência total (p50/p95) entre `tmpfs` frio vs `TEMPLATE` + `worktree`.

---

## 5. Riscos e Mitigações
- **Vazamento de containers ou bancos órfãos em crash do worker:** Implementar *reaper* periódico limpando containers/redes/bancos `cg-*` com TTL excedido.
- **Conexões presas impedindo `DROP DATABASE`:** Usar `DROP DATABASE ... WITH (FORCE)` (Postgres 13+).

---

## 6. Critérios de Pronto (Definition of Done)
- [ ] 10 incidentes simultâneos em módulos diferentes processados em paralelo sem colisão nem vazamento de recursos Docker.
- [ ] Tempo de setup de banco por iteração reduzido para menos de 500 ms no modo `TEMPLATE`.
