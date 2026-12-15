# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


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

    @field_validator("message")
    @classmethod
    def _cap_message(cls, value: str) -> str:
        return value[:MAX_MESSAGE_CHARS]


# Limites do que o daemon guarda e manda ao modelo: um evento enorme (de um SDK com
# defeito ou de quem tem o token) não pode encher o disco nem o prompt.
MAX_MESSAGE_CHARS = 8_000
MAX_FRAMES = 200
MAX_CAUSES = 10

# Commit ou ref do git: vai para `git checkout`, então nada de opção ("-...") nem "..".
COMMIT_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")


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

    @field_validator("commit_sha")
    @classmethod
    def _safe_commit(cls, value: str) -> str:
        # Fora do padrão vira "HEAD" em vez de recusar o evento: o SDK monta este modelo
        # dentro do `except` da aplicação, e um REPROMEND_COMMIT_SHA como "1.0+build.5"
        # trocava a exceção dela por um ValidationError (e o incidente se perdia).
        if not COMMIT_REF.fullmatch(value) or ".." in value:
            return "HEAD"
        return value

    @field_validator("exception_message")
    @classmethod
    def _cap_message(cls, value: str) -> str:
        return value[:MAX_MESSAGE_CHARS]

    @field_validator("frames")
    @classmethod
    def _cap_frames(cls, value: list[StackFrame]) -> list[StackFrame]:
        # Os últimos quadros são os que importam (onde a exceção nasceu).
        return value[-MAX_FRAMES:]

    @field_validator("causes")
    @classmethod
    def _cap_causes(cls, value: list[ExceptionInfo]) -> list[ExceptionInfo]:
        return value[:MAX_CAUSES]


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
