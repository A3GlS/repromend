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


class ExceptionInfo(BaseModel):
    """Uma exceção da cadeia (`raise ... from ...` ou erro durante o tratamento de outro).

    `url` é a URL que a biblioteca HTTP estava chamando (httpx/requests guardam em
    `exc.request.url`), já sem query string nem usuário/senha; `status_code` vem de
    `exc.response.status_code` quando a exceção é de uma resposta HTTP.
    """

    type: str
    module: str | None = None
    message: str = ""
    url: str | None = None
    status_code: int | None = None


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
    # Módulo da exceção (ex.: "httpx") e a cadeia de causas, da mais externa para a
    # mais interna. Opcionais: eventos de SDKs antigos continuam válidos.
    exception_module: str | None = None
    exception_url: str | None = None
    exception_status_code: int | None = None
    causes: list[ExceptionInfo] = Field(default_factory=list)


class ExternalDiagnosis(BaseModel):
    """Triagem: o erro vem de um serviço de terceiros, não de um bug no código."""

    service: str
    category: str
    diagnosis: str
    action: str
    host: str | None = None
    rule: str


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
