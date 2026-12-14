# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
"""Ponto de entrada do núcleo do modo proativo.

Ainda não implementado: quem recebe o PR (webhook, `audit-pr`) já pode chamar esta
função e, nos testes, trocá-la por um dublê.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from repromend.schemas.config import AgentScopeConfig, SandboxConfig
from repromend.schemas.proactive import PRChangeSet, ProactiveReport

ProgressCallback = Callable[[str, dict[str, Any]], None]


def audit_changeset(
    changeset: PRChangeSet,
    agent: AgentScopeConfig,
    sandbox: SandboxConfig,
    *,
    repo_path: Path,
    state_dir: Path,
    model: str,
    progress: ProgressCallback | None = None,
) -> ProactiveReport:
    """Analisa as mudanças com a memória do agente, gera testes de borda, roda na sandbox
    no `head_sha` e devolve só o que foi provado."""
    raise NotImplementedError("núcleo do modo proativo ainda em desenvolvimento")
