# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Adaptadores de ingestão de telemetria externa para o daemon."""

from repromend.daemon.ingest.base import MalformedPayloadError, TelemetryAdapter
from repromend.daemon.ingest.sentry_adapter import SentryAdapter, verify_sentry_signature

__all__ = [
    "MalformedPayloadError",
    "SentryAdapter",
    "TelemetryAdapter",
    "verify_sentry_signature",
]
