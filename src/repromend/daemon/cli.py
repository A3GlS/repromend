# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import os
from pathlib import Path
from typing import Annotated

import typer
import uvicorn

from repromend.daemon import alerts
from repromend.daemon.auth import TOKEN_ENV, configured_token, is_loopback_host, token_problem
from repromend.daemon.orchestrator.loop import HealingOrchestrator
from repromend.daemon.sandbox.runner import SandboxRunner
from repromend.daemon.scope.ast_mapper import build_scope_context, match_agent_for_file
from repromend.daemon.storage import EventStore
from repromend.daemon.triage import triage_event
from repromend.daemon.vcs.github_pr import GitHubPRCreator
from repromend.schemas.config import DEFAULT_LLM_MODEL, load_scope_config

app = typer.Typer(help="ReproMend CLI — guardião autônomo de debug por módulo.")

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
def init(output: Path | None = None) -> None:
    target = output or Path("agent-scope.yaml")
    """Gera um arquivo agent-scope.yaml inicial."""
    if target.exists():
        typer.echo(f"Arquivo já existe: {target}", err=True)
        raise typer.Exit(code=1)
    target.write_text(DEFAULT_SCOPE_TEMPLATE, encoding="utf-8")
    typer.echo(f"Criado {target} com sucesso.")


@app.command("validate-config")
def validate_config(path: Path | None = None) -> None:
    """Valida a sintaxe e os contratos do agent-scope.yaml."""
    cfg = load_scope_config(path or Path("agent-scope.yaml"))
    typer.echo(f"Configuração válida: {len(cfg.agents)} agente(s) configurado(s).")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8787, reload: bool = False) -> None:
    """Inicia o daemon HTTP de ingestão de eventos e o painel (/ui)."""
    token = configured_token()
    problem = token_problem(token)
    if problem:
        typer.echo(problem, err=True)
        raise typer.Exit(code=2)
    if token is None and not is_loopback_host(host):
        typer.echo(
            f"Recusado: --host {host} expõe o daemon na rede sem autenticação. "
            f"Defina {TOKEN_ENV} ou use --host 127.0.0.1. Para gerar um token: "
            'python -c "import secrets; print(secrets.token_urlsafe(32))"',
            err=True,
        )
        raise typer.Exit(code=2)
    uvicorn.run("repromend.daemon.api:app", host=host, port=port, reload=reload)


@app.command()
def smoke(
    repo_path: Annotated[
        Path, typer.Argument(help="Caminho do repositório alvo (ex: seu ERP)")
    ],
    scope_file: Annotated[
        Path | None, typer.Option(help="Caminho customizado para agent-scope.yaml")
    ] = None,
    agent_name: Annotated[
        str | None, typer.Option(help="Nome do agente a testar")
    ] = None,
) -> None:
    """Executa smoke test na sandbox Docker + Postgres tmpfs sem chamar LLM."""
    resolved_repo = repo_path.resolve()
    cfg_path = scope_file or (resolved_repo / "agent-scope.yaml")
    config = load_scope_config(cfg_path)

    agent = (
        next((a for a in config.agents if a.name == agent_name), None)
        if agent_name
        else config.agents[0]
    )
    if agent is None:
        typer.echo(f"Agente não encontrado: {agent_name}", err=True)
        raise typer.Exit(code=1)

    typer.echo(f"Executando smoke test na sandbox para '{agent.name}'...")
    runner = SandboxRunner(resolved_repo)
    result = runner.run_validation(sandbox_cfg=config.sandbox, agent_cfg=agent, commit_sha="HEAD")

    typer.echo(
        f"Run ID: {result.run_id} | Sucesso: {result.success} | Etapa falha: {result.failed_stage}"
    )
    for step in result.executions:
        typer.echo(f"\n$ {step.command} (exit={step.exit_code}, {step.duration_seconds}s)")
        if step.stdout:
            typer.echo(step.stdout[:1000])
        if step.stderr:
            typer.echo(f"STDERR: {step.stderr[:1000]}")

    if not result.success:
        raise typer.Exit(code=1)


@app.command()
def replay(
    event_file: Annotated[
        str, typer.Argument(help="Caminho do JSON do evento ou event_id salvo")
    ],
    repo_path: Annotated[
        Path | None, typer.Option(help="Caminho do repositório alvo")
    ] = None,
    scope_file: Annotated[
        Path | None, typer.Option(help="Caminho para agent-scope.yaml")
    ] = None,
    model: Annotated[
        str | None, typer.Option(help="Modelo LiteLLM a usar")
    ] = None,
    state_dir: Annotated[
        Path | None, typer.Option(help="Diretório de estado local")
    ] = None,
    open_pr: Annotated[
        bool, typer.Option(help="Abre PR real no GitHub em vez de salvar rascunho")
    ] = False,
    skip_triage: Annotated[
        bool,
        typer.Option(help="Roda o ciclo mesmo se a triagem disser que a falha é externa"),
    ] = False,
) -> None:
    """Reexecuta localmente um ErrorEvent salvo para depurar prompts e correções."""
    resolved_repo = (repo_path or Path(os.getenv("REPROMEND_REPO_PATH", "."))).resolve()
    resolved_state = state_dir or Path(os.getenv("REPROMEND_STATE_DIR", ".repromend"))
    resolved_model = model or os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL)
    cfg_path = scope_file or (resolved_repo / "agent-scope.yaml")
    config = load_scope_config(cfg_path)

    store = EventStore(resolved_state)
    event = store.load_event(event_file)
    agent = match_agent_for_file(event.culprit_file, config)

    diagnosis = None if skip_triage else triage_event(event, config)
    if diagnosis is not None:
        typer.echo(f"Problema externo ({diagnosis.service}), não é bug no código.")
        typer.echo(diagnosis.diagnosis)
        typer.echo(f"O que fazer: {diagnosis.action}")
        typer.echo(f"Regra: {diagnosis.rule}. Use --skip-triage para rodar o ciclo mesmo assim.")
        return

    if agent is None:
        typer.echo(f"Arquivo '{event.culprit_file}' fora de qualquer owner_paths.", err=True)
        raise typer.Exit(code=1)

    typer.echo(
        f"Replay do incidente {event.event_id} no agente '{agent.name}' "
        f"(modelo={resolved_model})..."
    )
    context = build_scope_context(resolved_repo, agent, event.culprit_file, resolved_state)
    runner = SandboxRunner(resolved_repo)
    orchestrator = HealingOrchestrator(
        model=resolved_model,
        runner=runner,
        state_dir=resolved_state,
        api_base=os.getenv("LLM_API_BASE") or None,
        progress=lambda step, data: store.append_progress(event.event_id, step, data),
    )

    outcome = orchestrator.heal(event=event, sandbox_cfg=config.sandbox, context=context)
    typer.echo(f"Resultado: status={outcome.status} | iterações={outcome.iterations_used}")

    pr_result = None
    if outcome.status == "fixed":
        pr_creator = GitHubPRCreator(
            dry_run=not open_pr, drafts_dir=resolved_state / "pr_drafts"
        )
        pr_result = pr_creator.create_fix_pr(
            agent.name, event, outcome, agent=agent, sandbox=config.sandbox
        )
        store.append_progress(
            event.event_id, "pr", {"message": pr_result.message, "url": pr_result.pr_url}
        )
        typer.echo(pr_result.message)
    elif outcome.last_stderr:
        typer.echo(outcome.last_stderr[:1500])

    store.save_outcome(event.event_id, agent.name, outcome, pr_result)


@app.command("alert-test")
def alert_test() -> None:
    """Envia um alerta de exemplo para REPROMEND_ALERT_WEBHOOK_URL (confere o receptor)."""
    from repromend.schemas.events import ErrorEvent, ExternalDiagnosis

    url = alerts.webhook_url()
    if url is None:
        typer.echo(f"Defina {alerts.ALERT_URL_ENV} com uma URL http(s).", err=True)
        raise typer.Exit(code=1)
    event = ErrorEvent(
        event_id="alerttest",
        fingerprint="alerttest",
        environment="teste",
        exception_type="ReadTimeout",
        exception_message="The read operation timed out",
        culprit_file="app/clientes/sync.py",
        culprit_function="sincronizar_clientes",
        frames=[],
    )
    diagnosis = ExternalDiagnosis(
        service="API de exemplo",
        category="timeout",
        diagnosis="A chamada ao serviço api.exemplo.com passou do tempo limite.",
        action="Este é um alerta de teste do ReproMend: nada a fazer.",
        host="api.exemplo.com",
        rule="alert-test",
    )
    payload = alerts.build_alert(event, "external", diagnosis=diagnosis)
    ok, detail = alerts.send_alert(payload, url, os.getenv(alerts.ALERT_TOKEN_ENV) or None)
    typer.echo(f"Alerta de teste: {detail}")
    if not ok:
        raise typer.Exit(code=1)
