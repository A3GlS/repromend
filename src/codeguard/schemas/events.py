# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class StackFrame(BaseModel):
    filename: str
    lineno: int
    function: str
    code_line: str | None = None


class RequestContext(BaseModel):
    method: str
    path: str
    query_params: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None


class ErrorEvent(BaseModel):
    event_id: str
    fingerprint: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    environment: str = "staging"
    commit_sha: str = "HEAD"
    exception_type: str
    exception_message: str
    culprit_file: str
    culprit_function: str
    frames: list[StackFrame]
    request: RequestContext | None = None


class CommandExecution(BaseModel):
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float


class SandboxResult(BaseModel):
    run_id: str
    success: bool
    failed_stage: str | None = None
    executions: list[CommandExecution] = Field(default_factory=list)
