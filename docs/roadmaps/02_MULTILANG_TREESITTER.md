# Roadmap Etapa 2 (v0.4.0) — Suporte Multi-Linguagem com Tree-sitter

## 1. Objetivo
Remover o acoplamento exclusivo ao módulo `ast` do Python e ao `pytest`, tornando o **CodeGuard Agent** compatível com times poliglotas — começando por **TypeScript/Node.js (Next.js / Express / Fastify)** e **Go**, mantendo Python como cidadão de primeira classe.

---

## 2. Pré-requisitos
- Interface clara entre `scope/ast_mapper.py`, `sandbox/runner.py` e `orchestrator/loop.py`.

---

## 3. Escopo Técnico e Arquitetura

### Novas abstrações
- `src/codeguard/daemon/languages/base.py`: protocolo `LanguagePlugin` contendo:
  - `extract_signatures(file_path) -> str`
  - `parse_stack_trace(raw_trace) -> list[StackFrame]`
  - `default_test_command()` e `default_lint_command()`
  - `repro_test_template()`
- `src/codeguard/daemon/languages/treesitter_mapper.py`: extrator universal de assinaturas (funções, classes, interfaces, structs, exports) usando `tree-sitter` e gramáticas oficiais (`tree-sitter-python`, `tree-sitter-typescript`, `tree-sitter-go`).
- `src/codeguard/daemon/languages/plugins/`:
  - `python_plugin.py` (`pytest` + `ruff`)
  - `typescript_plugin.py` (`vitest` / `jest` + `eslint` / `tsc --noEmit`)
  - `go_plugin.py` (`go test` + `golangci-lint`)

### SDKs de captura leve
- Pacote npm `@codeguard/sdk-node` (middleware Express/Fastify + handler Next.js Route Handlers) emitindo o mesmo contrato JSON `ErrorEvent`.

---

## 4. Plano de Entregas (Checklist)

- [ ] **2.1 Interface `LanguagePlugin`:** Refatorar `ast_mapper.py` e `loop.py` para consultar o plugin configurado em `agent.language` (default `python`).
- [ ] **2.2 Motor Tree-sitter:** Implementar extração de assinaturas públicas para Python, TypeScript e Go via queries Tree-sitter (`.scm`).
- [ ] **2.3 Plugin TypeScript/Node:** Validar reprodução de erros com `vitest`, checagem de tipos (`tsc --noEmit`) e sanitização de stack traces compilados (suporte a Source Maps).
- [ ] **2.4 Plugin Go:** Validar reprodução com `go test ./...` e parsing de panics/errors Go.
- [ ] **2.5 SDK Node/TS:** Criar subpacote `sdks/node/` publicável no npm com os mesmos padrões de redação PII e fingerprint.

---

## 5. Riscos e Mitigações
- **Stack traces minificados ou transpilados em JS/TS:** Exigir `--enable-source-maps` ou resolução de `.map` na captura para mapear o `culprit_file` real no repositório.
- **Instalação pesada de gramáticas C/Rust:** Disponibilizar cada linguagem como extra opcional no `pyproject.toml` (`pip install codeguard-agent[ts,go]`).

---

## 6. Critérios de Pronto (Definition of Done)
- [ ] Mesma instância do daemon protege simultaneamente um módulo Python (FastAPI) e um módulo TypeScript (Next.js/Node) declarados no mesmo `agent-scope.yaml`.
- [ ] Testes automatizados de extração Tree-sitter passando para as 3 linguagens.
