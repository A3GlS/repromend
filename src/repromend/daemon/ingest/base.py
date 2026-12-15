# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Contrato comum para adaptadores de telemetria externa."""

from collections.abc import Mapping
from typing import Any, Protocol

from repromend.schemas.events import ErrorEvent


class MalformedPayloadError(ValueError):
    """Payload externo malformado: a rota responde 422 com mensagem curta, nunca 500."""


class TelemetryAdapter(Protocol):
    """Converte um payload externo no contrato canônico `ErrorEvent` (ou None se ignorável)."""

    name: str

    def parse_event(
        self,
        payload: dict[str, Any],
        headers: Mapping[str, str] | None = None,
    ) -> ErrorEvent | None: ...
