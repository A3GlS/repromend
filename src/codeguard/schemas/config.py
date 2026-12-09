# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

DEFAULT_LLM_MODEL = "anthropic/claude-sonnet-5-5"


class PostgresServiceConfig(BaseModel):
    image: str = "postgres:16-alpine"
    tmpfs: bool = True
    tmpfs_size: str = "256m"
    db: str = "erp_test"
    user: str = "test"
    password: str = "test"


class SandboxConfig(BaseModel):
    base_image: str = "python:3.12-slim"
    network_access: bool = False
    mem_limit: str = "1g"
    cpu_cores: float = 1.0
    timeout_seconds: int = Field(
        default=120,
        ge=1,
        description="Limite de tempo de cada comando (setup, lint e cada etapa de teste).",
    )
    postgres: PostgresServiceConfig | None = None
    setup_commands: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Variáveis extras para o container da aplicação. Vencem as geradas pelo runner "
            "(DATABASE_URL e CODEGUARD_PG_*)."
        ),
    )


class TestCommandsConfig(BaseModel):
    repro_dir: str = "tests/regressions"
    unit: str
    contract: str | None = None


class GuardrailsConfig(BaseModel):
    max_iterations: int = Field(default=4, ge=1, le=10)
    max_files_modified: int = Field(default=3, ge=1, le=10)
    cooldown_minutes: int = Field(default=20, ge=1)
    require_repro_test: bool = True
    auto_merge: bool = False


class AgentScopeConfig(BaseModel):
    name: str
    owner_paths: list[str] = Field(min_length=1)
    read_only_context: list[str] = Field(default_factory=list)
    test_commands: TestCommandsConfig
    lint_command: str | None = None
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)


class ScopeFileConfig(BaseModel):
    version: Literal[1] = 1
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    agents: list[AgentScopeConfig] = Field(min_length=1)


def load_scope_config(path: str | Path = "agent-scope.yaml") -> ScopeFileConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return ScopeFileConfig.model_validate(raw)
