# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import hashlib
import logging
import os
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from repromend.daemon.alerts import build_alert, notify
from repromend.daemon.auth import configured_token, require_access, token_problem
from repromend.daemon.cooldown import CooldownStore
from repromend.daemon.orchestrator.loop import HealingOrchestrator, HealingOutcome
from repromend.daemon.sandbox.runner import SandboxRunner, remove_orphans
from repromend.daemon.scope.ast_mapper import build_scope_context, match_agent_for_file
from repromend.daemon.storage import EventStore, is_safe_event_id
from repromend.daemon.triage import external_fingerprint, triage_event
from repromend.daemon.vcs.github_pr import GitHubPRCreator, PRResult
from repromend.schemas.config import (
    DEFAULT_LLM_MODEL,
    AgentScopeConfig,
    SandboxConfig,
    load_scope_config,
)
from repromend.schemas.events import ErrorEvent, ExternalDiagnosis

logger = logging.getLogger("repromend.daemon")

REPO_PATH = Path(os.getenv("REPROMEND_REPO_PATH", "/workspace/repo")).resolve()
SCOPE_FILE = Path(os.getenv("REPROMEND_SCOPE_FILE", str(REPO_PATH / "agent-scope.yaml")))
STATE_DIR = Path(os.getenv("REPROMEND_STATE_DIR", ".repromend"))
LLM_MODEL = os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL)
LLM_API_BASE = os.getenv("LLM_API_BASE") or None
LLM_TIMEOUT_SECONDS = float(os.getenv("REPROMEND_LLM_TIMEOUT_SECONDS", "300"))

_TOKEN_PROBLEM = token_problem(configured_token())
if _TOKEN_PROBLEM:
    raise RuntimeError(_TOKEN_PROBLEM)

# Recebem eventos (custam LLM e containers) ou expõem código e stack traces.
PROTECTED = [Depends(require_access)]

# Retomar no início os incidentes que um reinício deixou pela metade (a fila é em memória).
RESUME_ON_START = os.getenv("REPROMEND_RESUME_ON_START", "true").lower() != "false"
# Incidente mais velho que isso não é retomado (o código e o banco já mudaram; e um
# incidente preso de uma versão antiga não deve disparar um ciclo com o modelo).
RESUME_MAX_AGE_HOURS = float(os.getenv("REPROMEND_RESUME_MAX_AGE_HOURS", "24"))
# Retomadas por incidente: se o daemon cai sempre no mesmo ciclo, para de tentar.
MAX_RESUMES = 2
# Dona dos containers da sandbox deste daemon (uma por pasta de estado).
SANDBOX_INSTANCE = "daemon-" + hashlib.sha256(str(STATE_DIR.resolve()).encode()).hexdigest()[:12]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Antes de aceitar eventos: depois, a limpeza poderia derrubar a sandbox de um ciclo novo.
    _remove_sandbox_leftovers()
    if RESUME_ON_START:
        threading.Thread(target=resume_pending_jobs, name="repromend-resume", daemon=True).start()
    yield


app = FastAPI(title="ReproMend Daemon", version="0.2.0", lifespan=lifespan)
cooldown_store = CooldownStore(STATE_DIR / "state.db")
event_store = EventStore(STATE_DIR)

UI_PAGE = Path(__file__).parent / "ui" / "index.html"
# Um alerta por serviço externo a cada N minutos (quando o erro não cai em nenhum agente).
EXTERNAL_COOLDOWN_MINUTES = 20
# Tamanho máximo de um evento: o SDK manda bem menos (corpo da requisição limitado a 16 KB).
MAX_EVENT_BYTES = 1_000_000
# Ciclos de correção ao mesmo tempo (cada um sobe containers e chama o modelo); os demais
# esperam na fila. Falhas externas não entram aqui: não usam sandbox nem modelo.
MAX_CONCURRENT_JOBS = max(1, int(os.getenv("REPROMEND_MAX_CONCURRENT_JOBS", "1")))
_job_slots = threading.BoundedSemaphore(MAX_CONCURRENT_JOBS)


@app.middleware("http")
async def limit_event_size(request: Request, call_next: Any) -> Response:
    if request.method == "POST" and request.url.path == "/events":
        length = request.headers.get("content-length")
        if length is None or not length.isdigit():
            return JSONResponse({"detail": "Content-Length obrigatório."}, status_code=411)
        if int(length) > MAX_EVENT_BYTES:
            return JSONResponse({"detail": "Evento grande demais."}, status_code=413)
    return await call_next(request)


def _run_healing_job(event: ErrorEvent) -> None:
    def progress(step: str, data: dict[str, Any]) -> None:
        event_store.append_progress(event.event_id, step, data)

    try:
        if not _job_slots.acquire(blocking=False):
            progress("queued", {"running": MAX_CONCURRENT_JOBS})
            _job_slots.acquire()
        try:
            _heal(event, progress)
        finally:
            _job_slots.release()
    except Exception as exc:
        # Sem isso a falha some no log do BackgroundTasks e o painel fica "em andamento".
        logger.exception("Incidente %s falhou", event.event_id)
        detail = f"{type(exc).__name__}: {exc}"
        progress("error", {"message": detail})
        notify(build_alert(event, "error", error=detail), progress)


def _run_external_job(event: ErrorEvent, diagnosis: ExternalDiagnosis, agent: str | None) -> None:
    """Falha de terceiros: registra o diagnóstico e avisa, sem LLM, sandbox nem PR."""

    def progress(step: str, data: dict[str, Any]) -> None:
        event_store.append_progress(event.event_id, step, data)

    progress("triage", diagnosis.model_dump(mode="json"))
    outcome = HealingOutcome(status="external", iterations_used=0, external=diagnosis)
    event_store.save_outcome(event.event_id, agent, outcome)
    logger.info(
        "Incidente %s é externo (%s): %s", event.event_id, diagnosis.service, diagnosis.rule
    )
    notify(build_alert(event, "external", agent_name=agent, diagnosis=diagnosis), progress)


def _remove_sandbox_leftovers() -> None:
    try:
        removed = remove_orphans(SANDBOX_INSTANCE)
    except Exception:
        logger.warning("Não deu para limpar a sandbox de antes do reinício", exc_info=True)
        return
    if removed:
        logger.info("Removidos %s containers/redes da sandbox de antes do reinício", removed)


def resume_pending_jobs() -> list[str]:
    """Reprocessa, em ordem de chegada, os incidentes sem desfecho de antes do reinício.

    Fica de fora (com um erro na linha do tempo) o incidente velho demais ou que já foi
    retomado MAX_RESUMES vezes sem terminar.
    """
    resumed: list[str] = []
    cutoff = time.time() - RESUME_MAX_AGE_HOURS * 3600
    for event_id in event_store.pending_event_ids():
        progress = event_store.read_progress(event_id)
        attempts = sum(1 for entry in progress if entry.get("step") == "resumed")
        if attempts >= MAX_RESUMES:
            reason = f"não retomado: o ciclo já foi interrompido {attempts + 1} vezes"
        elif event_store.event_mtime(event_id) < cutoff:
            reason = f"não retomado: incidente com mais de {RESUME_MAX_AGE_HOURS:g} h"
        else:
            reason = None
        if reason is not None:
            event_store.append_progress(event_id, "error", {"message": reason})
            continue
        event_store.append_progress(event_id, "resumed", {"reason": "daemon reiniciado"})
        try:
            event = event_store.load_event(event_id)
        except Exception as exc:
            event_store.append_progress(event_id, "error", {"message": f"evento ilegível: {exc}"})
            continue
        resumed.append(event_id)
        _dispatch(event)
    if resumed:
        logger.info("Retomados %s incidente(s) de antes do reinício", len(resumed))
    return resumed


def _dispatch(event: ErrorEvent) -> None:
    """Roda o ciclo de um evento já aceito (cooldown já passou): externo ou correção."""
    try:
        config = load_scope_config(SCOPE_FILE)
        diagnosis = triage_event(event, config)
        agent = match_agent_for_file(event.culprit_file, config)
    except Exception as exc:
        event_store.append_progress(event.event_id, "error", {"message": f"{exc}"})
        return
    if diagnosis is not None:
        _run_external_job(event, diagnosis, agent.name if agent else None)
    else:
        _run_healing_job(event)


def _open_pr(
    agent: AgentScopeConfig, event: ErrorEvent, outcome: HealingOutcome, sandbox: SandboxConfig
) -> PRResult:
    """Abre o PR; se o GitHub falhar, guarda o rascunho em vez de perder a correção.

    Antes, uma falha aqui (GitHub fora do ar, token sem permissão) virava erro no ciclo
    inteiro: a correção já validada na sandbox não era salva em lugar nenhum.
    """
    drafts_dir = STATE_DIR / "pr_drafts"
    try:
        return GitHubPRCreator(drafts_dir=drafts_dir).create_fix_pr(
            agent.name, event, outcome, agent=agent, sandbox=sandbox
        )
    except Exception as exc:
        logger.exception("PR do incidente %s não foi aberto", event.event_id)
        draft = GitHubPRCreator(dry_run=True, drafts_dir=drafts_dir).create_fix_pr(
            agent.name, event, outcome, agent=agent, sandbox=sandbox
        )
        draft.message = (
            f"O PR não foi aberto ({type(exc).__name__}). Rascunho salvo em "
            f"{draft.draft_path}; abra o PR à mão ou rode o replay depois."
        )
        return draft


def _heal(event: ErrorEvent, progress: Any) -> None:
    config = load_scope_config(SCOPE_FILE)
    agent = match_agent_for_file(event.culprit_file, config)
    if agent is None:
        # O agent-scope.yaml mudou entre a chegada e o processamento.
        raise RuntimeError(f"Nenhum agente cuida mais de {event.culprit_file}")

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
    runner = SandboxRunner(REPO_PATH, instance=SANDBOX_INSTANCE)
    orchestrator = HealingOrchestrator(
        model=LLM_MODEL,
        runner=runner,
        state_dir=STATE_DIR,
        api_base=LLM_API_BASE,
        progress=progress,
        llm_timeout_seconds=LLM_TIMEOUT_SECONDS,
    )

    outcome = orchestrator.heal(event=event, sandbox_cfg=config.sandbox, context=context)

    pr_result = None
    if outcome.status == "fixed":
        pr_result = _open_pr(agent, event, outcome, config.sandbox)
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
    notify(
        build_alert(
            event,
            "fixed" if outcome.status == "fixed" else "not_fixed",
            agent_name=agent.name,
            outcome=outcome,
            pr_url=pr_result.pr_url if pr_result else None,
        ),
        progress,
    )


def _save_new_event(event: ErrorEvent) -> None:
    try:
        event_store.save_event(event)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="event_id já recebido") from None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.2.0"}


@app.get("/incidents", dependencies=PROTECTED)
def list_incidents(limit: int = 20) -> dict[str, list[dict[str, Any]]]:
    return {"incidents": event_store.list_recent_outcomes(limit=limit)}


@app.post("/events", status_code=202, dependencies=PROTECTED)
def ingest_event(event: ErrorEvent, background_tasks: BackgroundTasks) -> dict[str, str]:
    if not is_safe_event_id(event.event_id):
        raise HTTPException(status_code=422, detail="event_id inválido")
    if event_store.has_event(event.event_id):
        # Reenviar um event_id já salvo sobrescreveria o incidente e misturaria as linhas
        # do tempo; o SDK gera um uuid novo a cada erro.
        raise HTTPException(status_code=409, detail="event_id já recebido")
    config = load_scope_config(SCOPE_FILE)
    agent = match_agent_for_file(event.culprit_file, config)

    # Triagem antes do escopo: a falha de um serviço de terceiros costuma nascer em código
    # compartilhado (cliente HTTP, sessão do banco) que nenhum agente cuida.
    diagnosis = triage_event(event, config)
    if diagnosis is not None:
        allowed = cooldown_store.should_process(
            fingerprint=external_fingerprint(diagnosis),
            agent_name="external",
            cooldown_minutes=(
                agent.guardrails.cooldown_minutes if agent else EXTERNAL_COOLDOWN_MINUTES
            ),
        )
        if not allowed:
            return {"status": "deduplicated", "external": diagnosis.service}
        agent_name = agent.name if agent else None
        _save_new_event(event)
        event_store.append_progress(event.event_id, "received", {"agent": agent_name})
        background_tasks.add_task(_run_external_job, event, diagnosis, agent_name)
        return {"status": "external", "service": diagnosis.service, "event_id": event.event_id}

    if agent is None:
        return {"status": "ignored", "reason": "file_outside_any_agent_scope"}

    allowed = cooldown_store.should_process(
        fingerprint=event.fingerprint,
        agent_name=agent.name,
        cooldown_minutes=agent.guardrails.cooldown_minutes,
    )
    if not allowed:
        return {"status": "deduplicated", "agent": agent.name}

    _save_new_event(event)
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


@app.get("/api/info", dependencies=PROTECTED)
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


@app.get("/api/incidents", dependencies=PROTECTED)
def api_incidents(limit: int = 50) -> dict[str, list[dict[str, Any]]]:
    return {"incidents": event_store.list_incidents(limit=limit)}


@app.get("/api/incidents/{event_id}", dependencies=PROTECTED)
def api_incident(event_id: str) -> dict[str, Any]:
    detail = event_store.incident_detail(event_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Incidente não encontrado")
    return detail
