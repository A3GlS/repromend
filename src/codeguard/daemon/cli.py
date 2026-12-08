from pathlib import Path

import typer
import uvicorn

from codeguard.schemas.config import load_scope_config

app = typer.Typer(help="CodeGuard Agent CLI — guardião autônomo de debug por módulo.")

DEFAULT_SCOPE_TEMPLATE = """\
version: 1

sandbox:
  base_image: "erp-sandbox:test"
  network_access: false
  postgres:
    image: "postgres:16-alpine"
    tmpfs: true
    db: "erp_test"
    user: "test"
    password: "test"
  setup_commands:
    - "alembic upgrade head"

agents:
  - name: "module-guardian"
    owner_paths:
      - "app/modules/example/**"
    read_only_context: []
    test_commands:
      repro_dir: "tests/regressions"
      unit: "pytest tests/example -x -q"
    lint_command: "ruff check app/modules/example"
    guardrails:
      max_iterations: 4
      max_files_modified: 3
      cooldown_minutes: 20
      require_repro_test: true
      auto_merge: false
"""


@app.command()
def init(output: Path = Path("agent-scope.yaml")) -> None:
    """Gera um arquivo agent-scope.yaml inicial."""
    if output.exists():
        typer.echo(f"Arquivo já existe: {output}", err=True)
        raise typer.Exit(code=1)
    output.write_text(DEFAULT_SCOPE_TEMPLATE, encoding="utf-8")
    typer.echo(f"Criado {output} com sucesso.")


@app.command("validate-config")
def validate_config(path: Path = Path("agent-scope.yaml")) -> None:
    """Valida a sintaxe e os contratos do agent-scope.yaml."""
    cfg = load_scope_config(path)
    typer.echo(f"Configuração válida: {len(cfg.agents)} agente(s) configurado(s).")


@app.command()
def serve(host: str = "0.0.0.0", port: int = 8787, reload: bool = False) -> None:
    """Inicia o daemon HTTP de ingestão de eventos."""
    uvicorn.run("codeguard.daemon.api:app", host=host, port=port, reload=reload)
