# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

"""Alertas por webhook: um aviso por incidente, com o desfecho e o que fazer.

O daemon faz um POST com JSON para `REPROMEND_ALERT_WEBHOOK_URL` (n8n, Make, Zapier ou um
sistema seu, que podem repassar para WhatsApp, Telegram, e-mail...). Com
`REPROMEND_ALERT_TOKEN`, o pedido leva `Authorization: Bearer <token>` para o receptor
conferir a origem. O campo `text` já vem pronto para ser enviado como mensagem.

Falha no envio nunca derruba o ciclo: vira um passo "alert" na linha do tempo.
"""

import os
from typing import Any, Literal

import httpx

from repromend.daemon.orchestrator.loop import HealingOutcome
from repromend.schemas.events import ErrorEvent, ExternalDiagnosis
from repromend.sdk.sanitizer import strip_url_secrets

ALERT_URL_ENV = "REPROMEND_ALERT_WEBHOOK_URL"
ALERT_TOKEN_ENV = "REPROMEND_ALERT_TOKEN"
PUBLIC_URL_ENV = "REPROMEND_PUBLIC_URL"
ALERT_TIMEOUT_SECONDS = 5.0
MAX_MESSAGE_CHARS = 500

AlertKind = Literal["external", "fixed", "not_fixed", "error"]

NOT_FIXED_REASONS = {
    "repro_failed": (
        "O agente não conseguiu reproduzir o erro num teste, então nada foi alterado."
    ),
    "max_iterations_exceeded": "A correção não passou na sandbox no limite de tentativas.",
    "guardrail_blocked": (
        "A correção proposta saía do escopo do módulo e foi bloqueada pelos guardrails."
    ),
}


def webhook_url() -> str | None:
    url = (os.getenv(ALERT_URL_ENV) or "").strip()
    return url if url.startswith(("http://", "https://")) else None


def panel_link(event_id: str) -> str | None:
    base = (os.getenv(PUBLIC_URL_ENV) or "").strip().rstrip("/")
    return f"{base}/ui?incident={event_id}" if base else None


def build_alert(
    event: ErrorEvent,
    kind: AlertKind,
    *,
    agent_name: str | None = None,
    diagnosis: ExternalDiagnosis | None = None,
    outcome: HealingOutcome | None = None,
    pr_url: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    message = strip_url_secrets(event.exception_message)[:MAX_MESSAGE_CHARS]
    where = f"{event.culprit_file}:{event.culprit_function}"
    request = f"{event.request.method} {event.request.path}" if event.request else None
    error_line = f"{event.exception_type}: {message}"
    action: str | None = None

    if kind == "external" and diagnosis is not None:
        severity = "warning"
        title = f"Problema externo: {diagnosis.service}"
        lines = [
            f"⚠️ {title} (não é bug no código)",
            diagnosis.diagnosis,
            f"O que fazer: {diagnosis.action}",
        ]
        action = diagnosis.action
    elif kind == "fixed":
        severity = "info"
        title = f"Correção pronta: {event.exception_type} em {event.culprit_function}"
        lines = [f"✅ {title}"]
        if outcome is not None and outcome.root_cause:
            lines.append(f"Causa: {outcome.root_cause}")
        if pr_url:
            lines.append(f"Pull Request para revisão: {pr_url}")
            action = "Revisar e aprovar o Pull Request."
        else:
            lines.append("Rascunho do PR salvo no daemon (modo rascunho).")
            action = "Revisar o rascunho do PR no painel."
    elif kind == "not_fixed":
        severity = "warning"
        status = outcome.status if outcome is not None else "?"
        title = f"Sem correção automática: {event.exception_type} em {event.culprit_function}"
        reason = NOT_FIXED_REASONS.get(status, f"O ciclo terminou com status {status}.")
        lines = [f"🟠 {title}", reason]
        action = "Ver o incidente no painel e corrigir manualmente."
    else:
        severity = "error"
        title = f"Erro no ciclo do ReproMend: {event.exception_type}"
        lines = [f"🔴 {title}", f"Falha: {error}" if error else "O ciclo falhou."]
        action = "Ver o log do daemon e o incidente no painel."

    lines.append(f"Erro: {error_line}")
    lines.append(f"Onde: {where}" + (f" · {request}" if request else ""))
    if agent_name:
        lines.append(f"Agente: {agent_name}")
    link = panel_link(event.event_id)
    if link:
        lines.append(f"Painel: {link}")

    return {
        "source": "repromend",
        "kind": kind,
        "severity": severity,
        "title": title,
        "text": "\n".join(lines),
        "action": action,
        "agent": agent_name,
        "incident": {
            "event_id": event.event_id,
            "timestamp": event.timestamp.isoformat(),
            "environment": event.environment,
            "commit_sha": event.commit_sha,
            "exception_type": event.exception_type,
            "exception_message": message,
            "culprit": where,
            "request": request,
        },
        "external": diagnosis.model_dump(mode="json") if diagnosis is not None else None,
        "outcome": (
            {
                "status": outcome.status,
                "iterations": outcome.iterations_used,
                "root_cause": outcome.root_cause,
            }
            if outcome is not None
            else None
        ),
        "pr_url": pr_url,
        "panel_url": link,
    }


def send_alert(payload: dict[str, Any], url: str, token: str | None = None) -> tuple[bool, str]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = httpx.post(url, json=payload, headers=headers, timeout=ALERT_TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        return False, f"falha ao enviar: {type(exc).__name__}"
    if response.is_success:
        return True, f"enviado (HTTP {response.status_code})"
    return False, f"o webhook respondeu HTTP {response.status_code}"


def notify(payload: dict[str, Any], progress: Any) -> None:
    """Envia o alerta se houver webhook configurado e registra o resultado na linha do tempo."""
    url = webhook_url()
    if url is None:
        return
    ok, detail = send_alert(payload, url, os.getenv(ALERT_TOKEN_ENV) or None)
    progress("alert", {"sent": ok, "kind": payload["kind"], "message": detail})
