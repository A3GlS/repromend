# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse

from codeguard.daemon.cooldown import CooldownStore
from codeguard.daemon.orchestrator.loop import HealingOrchestrator
from codeguard.daemon.sandbox.runner import SandboxRunner
from codeguard.daemon.scope.ast_mapper import build_scope_context, match_agent_for_file
from codeguard.daemon.storage import EventStore, is_safe_event_id
from codeguard.daemon.vcs.github_pr import GitHubPRCreator
from codeguard.schemas.config import DEFAULT_LLM_MODEL, load_scope_config
from codeguard.schemas.events import ErrorEvent

logger = logging.getLogger("codeguard.daemon")

REPO_PATH = Path(os.getenv("CODEGUARD_REPO_PATH", "/workspace/repo")).resolve()
SCOPE_FILE = Path(os.getenv("CODEGUARD_SCOPE_FILE", str(REPO_PATH / "agent-scope.yaml")))
STATE_DIR = Path(os.getenv("CODEGUARD_STATE_DIR", ".codeguard"))
LLM_MODEL = os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL)
LLM_API_BASE = os.getenv("LLM_API_BASE") or None

app = FastAPI(title="CodeGuard Daemon", version="0.2.0")
cooldown_store = CooldownStore(STATE_DIR / "state.db")
event_store = EventStore(STATE_DIR)

UI_PAGE = Path(__file__).parent / "ui" / "index.html"


def _run_healing_job(event: ErrorEvent) -> None:
    def progress(step: str, data: dict[str, Any]) -> None:
        event_store.append_progress(event.event_id, step, data)

    try:
        _heal(event, progress)
    except Exception as exc:
        # Sem isso a falha some no log do BackgroundTasks e o painel fica "em andamento".
        logger.exception("Incidente %s falhou", event.event_id)
        progress("error", {"message": f"{type(exc).__name__}: {exc}"})


def _heal(event: ErrorEvent, progress: Any) -> None:
    config = load_scope_config(SCOPE_FILE)
    agent = match_agent_for_file(event.culprit_file, config)
    if agent is None:
        return

    context = build_scope_context(REPO_PATH, agent, event.culprit_file, STATE_DIR)
    progress(
        "context_built",
        {
            "scope_files": sorted(context.scope_files),
            "read_only": sorted(context.read_only_signatures),
            "has_memory": bool(context.module_memory),
            "model": LLM_MODEL,
        },
    )
    runner = SandboxRunner(REPO_PATH)
    orchestrator = HealingOrchestrator(
        model=LLM_MODEL,
        runner=runner,
        state_dir=STATE_DIR,
        api_base=LLM_API_BASE,
        progress=progress,
    )

    outcome = orchestrator.heal(event=event, sandbox_cfg=config.sandbox, context=context)

    pr_result = None
    if outcome.status == "fixed":
        pr_creator = GitHubPRCreator(drafts_dir=STATE_DIR / "pr_drafts")
        pr_result = pr_creator.create_fix_pr(agent.name, event, outcome)
        progress("pr", {"message": pr_result.message, "url": pr_result.pr_url})

    event_store.save_outcome(
        event_id=event.event_id,
        agent_name=agent.name,
        outcome=outcome,
        pr_info=pr_result,
    )
    logger.info(
        "Incidente %s (%s) finalizado: status=%s iterações=%d pr=%s",
        event.event_id,
        agent.name,
        outcome.status,
        outcome.iterations_used,
        pr_result.pr_url if pr_result and pr_result.pr_url else "draft/none",
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.2.0"}


@app.get("/incidents")
def list_incidents(limit: int = 20) -> dict[str, list[dict[str, Any]]]:
    return {"incidents": event_store.list_recent_outcomes(limit=limit)}


@app.post("/events", status_code=202)
def ingest_event(event: ErrorEvent, background_tasks: BackgroundTasks) -> dict[str, str]:
    if not is_safe_event_id(event.event_id):
        raise HTTPException(status_code=422, detail="event_id inválido")
    config = load_scope_config(SCOPE_FILE)
    agent = match_agent_for_file(event.culprit_file, config)

    if agent is None:
        return {"status": "ignored", "reason": "file_outside_any_agent_scope"}

    allowed = cooldown_store.should_process(
        fingerprint=event.fingerprint,
        agent_name=agent.name,
        cooldown_minutes=agent.guardrails.cooldown_minutes,
    )
    if not allowed:
        return {"status": "deduplicated", "agent": agent.name}

    event_store.save_event(event)
    event_store.append_progress(event.event_id, "received", {"agent": agent.name})
    background_tasks.add_task(_run_healing_job, event)
    return {"status": "queued", "agent": agent.name, "event_id": event.event_id}


# --- Painel (/ui) ---


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse("/ui")


@app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
def ui() -> HTMLResponse:
    return HTMLResponse(UI_PAGE.read_text(encoding="utf-8"))


@app.get("/api/info")
def info() -> dict[str, Any]:
    try:
        agents = [agent.name for agent in load_scope_config(SCOPE_FILE).agents]
    except (OSError, ValueError):
        agents = []
    return {
        "version": "0.2.0",
        "repo_path": str(REPO_PATH),
        "state_dir": str(STATE_DIR.resolve()),
        "model": LLM_MODEL,
        "agents": agents,
    }


@app.get("/api/incidents")
def api_incidents(limit: int = 50) -> dict[str, list[dict[str, Any]]]:
    return {"incidents": event_store.list_incidents(limit=limit)}


@app.get("/api/incidents/{event_id}")
def api_incident(event_id: str) -> dict[str, Any]:
    detail = event_store.incident_detail(event_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Incidente não encontrado")
    return detail
