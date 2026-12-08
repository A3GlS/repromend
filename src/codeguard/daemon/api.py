import logging
import os
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI

from codeguard.daemon.cooldown import CooldownStore
from codeguard.daemon.orchestrator.loop import HealingOrchestrator
from codeguard.daemon.sandbox.runner import SandboxRunner
from codeguard.daemon.scope.ast_mapper import build_scope_context, match_agent_for_file
from codeguard.schemas.config import load_scope_config
from codeguard.schemas.events import ErrorEvent

logger = logging.getLogger("codeguard.daemon")

REPO_PATH = Path(os.getenv("CODEGUARD_REPO_PATH", "/workspace/repo")).resolve()
SCOPE_FILE = Path(os.getenv("CODEGUARD_SCOPE_FILE", str(REPO_PATH / "agent-scope.yaml")))
LLM_MODEL = os.getenv("LLM_MODEL", "anthropic/claude-3-7-sonnet-20250219")

app = FastAPI(title="CodeGuard Daemon", version="0.1.0")
cooldown_store = CooldownStore(os.getenv("CODEGUARD_STATE_DB", ".codeguard/state.db"))


def _run_healing_job(event: ErrorEvent) -> None:
    config = load_scope_config(SCOPE_FILE)
    agent = match_agent_for_file(event.culprit_file, config)
    if agent is None:
        return

    context = build_scope_context(REPO_PATH, agent, event.culprit_file)
    runner = SandboxRunner(REPO_PATH)
    orchestrator = HealingOrchestrator(model=LLM_MODEL, runner=runner, repo_path=REPO_PATH)

    outcome = orchestrator.heal(event=event, sandbox_cfg=config.sandbox, context=context)
    logger.info(
        "Incidente %s (%s) finalizado: status=%s iterações=%d",
        event.event_id,
        agent.name,
        outcome.status,
        outcome.iterations_used,
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/events", status_code=202)
def ingest_event(event: ErrorEvent, background_tasks: BackgroundTasks) -> dict[str, str]:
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

    background_tasks.add_task(_run_healing_job, event)
    return {"status": "queued", "agent": agent.name, "event_id": event.event_id}
