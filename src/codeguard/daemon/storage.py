# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from codeguard.schemas.events import ErrorEvent


class EventStore:
    """Persiste eventos recebidos e resultados de healing para auditoria e `codeguard replay`."""

    def __init__(self, state_dir: str | Path = ".codeguard") -> None:
        self.state_dir = Path(state_dir)
        self.events_dir = self.state_dir / "events"
        self.outcomes_dir = self.state_dir / "outcomes"
        self.events_dir.mkdir(parents=True, exist_ok=True)
        self.outcomes_dir.mkdir(parents=True, exist_ok=True)

    def save_event(self, event: ErrorEvent) -> Path:
        target = self.events_dir / f"{event.event_id}.json"
        target.write_text(event.model_dump_json(indent=2), encoding="utf-8")
        return target

    def load_event(self, path_or_id: str | Path) -> ErrorEvent:
        candidate = Path(path_or_id)
        if not candidate.is_file():
            candidate = self.events_dir / f"{path_or_id}.json"
        return ErrorEvent.model_validate_json(candidate.read_text(encoding="utf-8"))

    def save_outcome(
        self,
        event_id: str,
        agent_name: str,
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
