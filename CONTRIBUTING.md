# Contribuindo com o CodeGuard Agent

Obrigado pelo interesse em evoluir o **CodeGuard Agent**. Este projeto nasce com foco em código limpo, contratos tipados e isolamento rigoroso entre agente e aplicação alvo.

## Setup local

```bash
python -m venv .venv
source .venv/bin/activate  # ou .\.venv\Scripts\Activate.ps1 no Windows
pip install -e ".[sdk,daemon,dev]"
ruff check src tests
pytest -q
```

## Diretrizes de arquitetura para PRs

1. **Desacoplamento obrigatório:** Nunca adicione lógica específica de um projeto/ERP no núcleo do pacote. Toda customização deve acontecer via `agent-scope.yaml` ou adaptadores plugáveis.
2. **Segurança antes de conveniência:** Patches do agente nunca podem bypassar `_validate_guardrails`, nunca devem ter `auto_merge=True` por padrão e a sandbox deve manter rede isolada (`internal=True`) por padrão.
3. **Contratos explícitos:** Toda entrada/saída de LLM, evento ou configuração deve ser modelada com Pydantic v2.
4. **Higiene de commit:** Rode `ruff check src tests` e `pytest -q` antes de abrir o Pull Request. Use mensagens no padrão Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`).

## Onde contribuir

Consulte o [Roadmap Master](docs/ROADMAP.md) e os roadmaps individuais em `docs/roadmaps/` para escolher entregas abertas das próximas fases.
