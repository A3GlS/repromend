# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from repromend.schemas.events import ErrorEvent

# event_id vem de fora (POST /events) e vira nome de arquivo: só caracteres seguros.
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_FILE_CHARS = 200_000


def is_safe_event_id(event_id: str) -> bool:
    return bool(_SAFE_ID.fullmatch(event_id))


class EventStore:
    """Persiste eventos recebidos e resultados de healing para auditoria e `repromend replay`."""

    def __init__(self, state_dir: str | Path = ".repromend") -> None:
        self.state_dir = Path(state_dir)
        self.events_dir = self.state_dir / "events"
        self.outcomes_dir = self.state_dir / "outcomes"
        self.progress_dir = self.state_dir / "progress"
        self.llm_dir = self.state_dir / "llm"
        self.drafts_dir = self.state_dir / "pr_drafts"
        self.events_dir.mkdir(parents=True, exist_ok=True)
        self.outcomes_dir.mkdir(parents=True, exist_ok=True)
        self.progress_dir.mkdir(parents=True, exist_ok=True)

    def has_event(self, event_id: str) -> bool:
        return is_safe_event_id(event_id) and (self.events_dir / f"{event_id}.json").is_file()

    def save_event(self, event: ErrorEvent) -> Path:
        if not is_safe_event_id(event.event_id):
            raise ValueError(f"event_id inválido: {event.event_id!r}")
        target = self.events_dir / f"{event.event_id}.json"
        # Criação exclusiva ("x"): o `has_event` da rota é só um atalho; dois POSTs com o
        # mesmo event_id ao mesmo tempo passavam os dois por ele e o segundo sobrescrevia
        # o primeiro (ler antes de travar). Aqui só um consegue; o outro recebe
        # FileExistsError.
        with target.open("x", encoding="utf-8") as fh:
            fh.write(event.model_dump_json(indent=2))
        return target

    def load_event(self, path_or_id: str | Path) -> ErrorEvent:
        candidate = Path(path_or_id)
        if not candidate.is_file():
            candidate = self.events_dir / f"{path_or_id}.json"
        return ErrorEvent.model_validate_json(candidate.read_text(encoding="utf-8"))

    def save_outcome(
        self,
        event_id: str,
        agent_name: str | None,
        outcome: BaseModel,
        pr_info: BaseModel | None = None,
    ) -> Path:
        payload: dict[str, Any] = {
            "event_id": event_id,
            "agent_name": agent_name,
            "outcome": outcome.model_dump(mode="json"),
            "pr": pr_info.model_dump(mode="json") if pr_info is not None else None,
        }
        target = self.outcomes_dir / f"{event_id}.json"
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return target

    def list_recent_outcomes(self, limit: int = 20) -> list[dict[str, Any]]:
        files = sorted(
            self.outcomes_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:limit]
        results: list[dict[str, Any]] = []
        for file_path in files:
            try:
                results.append(json.loads(file_path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                continue
        return results

    # --- Linha do tempo do incidente (painel /ui) ---

    def append_progress(self, event_id: str, step: str, data: dict[str, Any] | None = None) -> None:
        """Acrescenta um passo à linha do tempo (`progress/<event_id>.jsonl`, só INSERT)."""
        if not is_safe_event_id(event_id):
            return
        entry = {"at": datetime.now(UTC).isoformat(), "step": step, **(data or {})}
        with (self.progress_dir / f"{event_id}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def read_progress(self, event_id: str) -> list[dict[str, Any]]:
        path = self.progress_dir / f"{event_id}.jsonl"
        if not is_safe_event_id(event_id) or not path.is_file():
            return []
        entries: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return entries

    def event_mtime(self, event_id: str) -> float:
        return (self.events_dir / f"{event_id}.json").stat().st_mtime

    def pending_event_ids(self) -> list[str]:
        """Incidentes aceitos que não terminaram (sem desfecho nem erro), por ordem de chegada.

        A fila de ciclos vive na memória do daemon: depois de um reinício, são estes que
        ficaram pela metade ou nem começaram.
        """
        pending: list[tuple[float, str]] = []
        for path in self.events_dir.glob("*.json"):
            event_id = path.stem
            if (self.outcomes_dir / f"{event_id}.json").is_file():
                continue
            progress = self.read_progress(event_id)
            if progress and progress[-1].get("step") == "error":
                continue
            pending.append((path.stat().st_mtime, event_id))
        return [event_id for _, event_id in sorted(pending)]

    def _read_json(self, path: Path) -> dict[str, Any] | None:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return loaded if isinstance(loaded, dict) else None

    def list_incidents(self, limit: int = 50) -> list[dict[str, Any]]:
        """Incidentes recebidos, do mais novo ao mais antigo, com a situação atual."""
        files = sorted(
            self.events_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )[:limit]
        incidents: list[dict[str, Any]] = []
        for path in files:
            event = self._read_json(path)
            if event is None:
                continue
            event_id = str(event.get("event_id", path.stem))
            progress = self.read_progress(event_id)
            outcome = self._read_json(self.outcomes_dir / f"{event_id}.json")
            incidents.append(
                {
                    "event_id": event_id,
                    "timestamp": event.get("timestamp"),
                    "exception_type": event.get("exception_type"),
                    "exception_message": event.get("exception_message"),
                    "culprit_file": event.get("culprit_file"),
                    "culprit_function": event.get("culprit_function"),
                    "agent": next(
                        (p["agent"] for p in progress if p.get("step") == "received"), None
                    ),
                    "status": _status_of(progress, outcome),
                    "last_step": progress[-1]["step"] if progress else None,
                    "updated_at": progress[-1]["at"] if progress else event.get("timestamp"),
                }
            )
        return incidents

    def is_running(self, event_id: str) -> bool:
        """O incidente ainda está na fila ou no meio do ciclo (sem desfecho e sem erro)."""
        progress = self.read_progress(event_id)
        outcome = self._read_json(self.outcomes_dir / f"{event_id}.json")
        return _status_of(progress, outcome) in {"received", "queued", "running", "waiting_llm"}

    def start_replay(self, event_id: str) -> None:
        """Prepara o incidente para rodar o ciclo de novo.

        O desfecho e as trocas com o LLM da rodada anterior vão para `replaced/`: o status
        volta a ser calculado pela linha do tempo, e o modo manual não reaproveita uma
        resposta antiga como se fosse da rodada nova. A linha do tempo fica inteira, com
        o passo `replay` separando as rodadas.
        """
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        outcome = self.outcomes_dir / f"{event_id}.json"
        if outcome.is_file():
            target = self.outcomes_dir / "replaced"
            target.mkdir(exist_ok=True)
            outcome.replace(target / f"{event_id}-{stamp}.json")
        exchanges = self.llm_dir / event_id
        if exchanges.is_dir():
            target = self.llm_dir / "replaced"
            target.mkdir(parents=True, exist_ok=True)
            exchanges.replace(target / f"{event_id}-{stamp}")
        self.append_progress(event_id, "replay", {})

    def incident_detail(self, event_id: str) -> dict[str, Any] | None:
        """Tudo de um incidente: evento, linha do tempo, trocas com o LLM, resultado e PR."""
        if not is_safe_event_id(event_id):
            return None
        event = self._read_json(self.events_dir / f"{event_id}.json")
        if event is None:
            return None
        progress = self.read_progress(event_id)
        outcome = self._read_json(self.outcomes_dir / f"{event_id}.json")
        draft_path = self.drafts_dir / f"pr_{event_id}.md"
        return {
            "event": event,
            "status": _status_of(progress, outcome),
            "progress": progress,
            "llm": self._llm_exchanges(event_id),
            "outcome": outcome,
            "pr_draft": _read_text(draft_path) if draft_path.is_file() else None,
        }

    def _llm_exchanges(self, event_id: str) -> list[dict[str, Any]]:
        exchange_dir = self.llm_dir / event_id
        if not exchange_dir.is_dir():
            return []
        exchanges: list[dict[str, Any]] = []
        for prompt in sorted(exchange_dir.glob("*.prompt.md")):
            stem = prompt.name.removesuffix(".prompt.md")
            response = exchange_dir / f"{stem}.response.json"
            error = exchange_dir / f"{stem}.error.txt"
            exchanges.append(
                {
                    "name": stem,
                    "prompt_file": str(prompt.resolve()),
                    "response_file": str(response.resolve()),
                    "prompt": _read_text(prompt),
                    "response": _read_text(response) if response.is_file() else None,
                    "error": _read_text(error) if error.is_file() else None,
                    "rejected": len(list(exchange_dir.glob(f"{stem}.response.rejected-*.json"))),
                }
            )
        return exchanges


def _read_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    return text if len(text) <= _MAX_FILE_CHARS else text[:_MAX_FILE_CHARS] + "\n[...]"


def _status_of(progress: list[dict[str, Any]], outcome: dict[str, Any] | None) -> str:
    if outcome is not None:
        return str(outcome.get("outcome", {}).get("status", "done"))
    if not progress:
        return "received"
    last = progress[-1].get("step")
    if last == "error":
        return "error"
    if last == "llm_request":
        return "waiting_llm"
    if last == "queued":
        return "queued"
    return "running"
