# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from repromend.daemon import alerts, api
from repromend.daemon.cooldown import CooldownStore
from repromend.daemon.orchestrator.loop import HealingOutcome
from repromend.daemon.storage import EventStore
from repromend.daemon.triage import SUPABASE_ACTION, hosts_of, triage_event
from repromend.schemas.config import ScopeFileConfig
from repromend.schemas.events import ErrorEvent, ExceptionInfo, StackFrame
from repromend.sdk.middleware import exception_causes, exception_info
from repromend.sdk.sanitizer import clean_url, strip_url_secrets

AGENTS = [{"name": "estoque", "owner_paths": ["app/**"], "test_commands": {"unit": "pytest"}}]


def _config(**extra: Any) -> ScopeFileConfig:
    return ScopeFileConfig.model_validate({"agents": AGENTS, **extra})


def _event_from(exc: BaseException, frames: list[StackFrame] | None = None) -> ErrorEvent:
    """Monta o evento como o SDK monta: tipo, módulo, URL, status e cadeia de causas."""
    info = exception_info(exc)
    return ErrorEvent(
        event_id="evt",
        fingerprint="fp",
        exception_type=info.type,
        exception_message=info.message,
        culprit_file="app/clientes/sync.py",
        culprit_function="sincronizar",
        frames=frames or [],
        exception_module=info.module,
        exception_url=info.url,
        exception_status_code=info.status_code,
        causes=exception_causes(exc),
    )


def _raised(exc: BaseException) -> BaseException:
    try:
        raise exc
    except BaseException as caught:
        return caught


def _http_status_error(status: int, url: str) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", url)
    response = httpx.Response(status, request=request)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        return exc
    raise AssertionError("raise_for_status deveria falhar")


def _event_with(info: ExceptionInfo, causes: list[ExceptionInfo] | None = None) -> ErrorEvent:
    return ErrorEvent(
        event_id="evt",
        fingerprint="fp",
        exception_type=info.type,
        exception_message=info.message,
        culprit_file="app/db.py",
        culprit_function="get_session",
        frames=[],
        exception_module=info.module,
        causes=causes or [],
    )


# --- SDK: o que vai no evento ---


def test_sdk_captures_url_without_secrets_and_status() -> None:
    exc = _http_status_error(429, "https://user:senha@api.recebedor.example/v1/clientes?key=123")
    info = exception_info(exc)
    assert info.module == "httpx"
    assert info.status_code == 429
    assert info.url == "https://api.recebedor.example/v1/clientes"
    assert "key=123" not in info.message and "senha" not in info.message


def test_sdk_walks_the_cause_chain() -> None:
    try:
        try:
            raise httpx.ConnectError("[Errno 111] Connection refused")
        except httpx.ConnectError as inner:
            raise RuntimeError("falha ao sincronizar clientes") from inner
    except RuntimeError as exc:
        causes = exception_causes(exc)
    assert [c.type for c in causes] == ["ConnectError"]
    assert causes[0].module == "httpx"


def test_strip_url_secrets_and_clean_url() -> None:
    text = "erro em https://u:p@api.x.com/v1/c?api_key=123#frag e http://h.com/a?b=1."
    assert strip_url_secrets(text) == "erro em https://api.x.com/v1/c e http://h.com/a."
    assert clean_url("https://u:p@api.x.com:8443/v1?x=1") == "https://api.x.com:8443/v1"
    assert clean_url("not a url") is None


# --- Regras prontas ---


def test_rate_limit_from_partner_api() -> None:
    exc = _http_status_error(429, "https://api.recebedor.example/v1/clientes")
    diagnosis = triage_event(_event_from(exc), _config())
    assert diagnosis is not None
    assert diagnosis.category == "rate_limit"
    assert diagnosis.service == "api.recebedor.example"
    assert "suporte" in diagnosis.action


@pytest.mark.parametrize(
    ("status", "category"), [(401, "access_denied"), (403, "access_denied"), (503, "unavailable")]
)
def test_http_status_categories(status: int, category: str) -> None:
    exc = _http_status_error(status, "https://api.recebedor.example/v1")
    diagnosis = triage_event(_event_from(exc), _config())
    assert diagnosis is not None and diagnosis.category == category


def test_http_404_is_not_external() -> None:
    exc = _http_status_error(404, "https://api.recebedor.example/v1/clientes/9")
    assert triage_event(_event_from(exc), _config()) is None


def test_timeout_with_url_from_request() -> None:
    request = httpx.Request("GET", "https://api.recebedor.example/v1/clientes")
    exc = _raised(httpx.ReadTimeout("The read operation timed out", request=request))
    diagnosis = triage_event(_event_from(exc), _config())
    assert diagnosis is not None
    assert diagnosis.category == "timeout"
    assert diagnosis.host == "api.recebedor.example"
    assert diagnosis.diagnosis.startswith("A chamada ao serviço api.recebedor.example")


def test_connection_error_wrapped_by_the_app() -> None:
    try:
        try:
            raise httpx.ConnectError("[Errno 111] Connection refused")
        except httpx.ConnectError as inner:
            raise RuntimeError("falha ao sincronizar clientes") from inner
    except RuntimeError as exc:
        event = _event_from(exc)
    diagnosis = triage_event(event, _config())
    assert diagnosis is not None and diagnosis.category == "connection"


def test_paused_supabase_database() -> None:
    message = (
        'connection to server at "db.abcd.supabase.co" (10.0.0.1), port 5432 failed: '
        "Connection refused"
    )
    event = _event_with(
        ExceptionInfo(type="OperationalError", module="sqlalchemy.exc", message=message),
        [ExceptionInfo(type="OperationalError", module="psycopg", message=message)],
    )
    diagnosis = triage_event(event, _config())
    assert diagnosis is not None
    assert diagnosis.category == "database"
    assert diagnosis.service == "Supabase"
    assert diagnosis.host == "db.abcd.supabase.co"
    assert diagnosis.action == SUPABASE_ACTION


def test_supabase_pooler_tenant_not_found() -> None:
    event = _event_with(
        ExceptionInfo(
            type="OperationalError", module="psycopg", message="FATAL: Tenant or user not found"
        )
    )
    diagnosis = triage_event(event, _config())
    assert diagnosis is not None and diagnosis.service == "Supabase"


def test_database_query_errors_are_code_bugs() -> None:
    event = _event_with(
        ExceptionInfo(
            type="ProgrammingError", module="psycopg", message='column "sku2" does not exist'
        )
    )
    assert triage_event(event, _config()) is None


def test_plain_bugs_are_not_external() -> None:
    assert triage_event(_event_from(_raised(ZeroDivisionError("division by zero"))), _config()) is (
        None
    )
    key_error = _raised(KeyError("https://api.recebedor.example/v1 sem campo 'id'"))
    assert triage_event(_event_from(key_error), _config()) is None


def test_builtin_timeout_needs_network_evidence() -> None:
    plain = _raised(TimeoutError("espera do lock"))
    assert triage_event(_event_from(plain), _config()) is None
    frames = [
        StackFrame(filename="<external>/httpcore/_sync/connection.py", lineno=1, function="f")
    ]
    diagnosis = triage_event(_event_from(plain, frames), _config())
    assert diagnosis is not None and diagnosis.category == "timeout"


# --- Serviços declarados no agent-scope.yaml ---

RECEBEDOR = {
    "name": "API do painel do recebedor",
    "hosts": ["*.recebedor.example"],
    "action": "Ligar para o suporte do recebedor e pedir a liberação do acesso.",
}


def test_declared_service_takes_over_builtin_text() -> None:
    request = httpx.Request("GET", "https://api.recebedor.example/v1/clientes")
    exc = _raised(httpx.ReadTimeout("timed out", request=request))
    diagnosis = triage_event(_event_from(exc), _config(external_services=[RECEBEDOR]))
    assert diagnosis is not None
    assert diagnosis.service == "API do painel do recebedor"
    assert diagnosis.action == RECEBEDOR["action"]
    assert diagnosis.category == "timeout"
    assert diagnosis.rule == "external_services: API do painel do recebedor"


def test_declared_hosts_only_still_need_a_real_failure() -> None:
    exc = _raised(ValueError("resposta inválida de https://api.recebedor.example/v1"))
    assert triage_event(_event_from(exc), _config(external_services=[RECEBEDOR])) is None


def test_declared_message_rule_and_builtin_switch() -> None:
    service = {
        "name": "Recebedor (cota diária)",
        "message_contains": ["limite diário de consultas"],
        "action": "Pedir aumento da cota ao suporte.",
    }
    exc = _raised(ValueError("Limite diário de consultas atingido"))
    config = _config(external_services=[service], builtin_external_rules=False)
    diagnosis = triage_event(_event_from(exc), config)
    assert diagnosis is not None and diagnosis.category == "declared"

    timeout = _raised(httpx.ReadTimeout("timed out"))
    assert triage_event(_event_from(timeout), config) is None


def test_declared_service_needs_a_rule() -> None:
    with pytest.raises(ValueError, match="declare hosts"):
        _config(external_services=[{"name": "x", "action": "y"}])


def test_hosts_of_reads_urls_and_messages() -> None:
    event = _event_with(
        ExceptionInfo(
            type="ConnectionError",
            module="requests.exceptions",
            message="HTTPSConnectionPool(host='api.parceiro.example', port=443): Read timed out.",
        )
    )
    assert hosts_of(event) == ["api.parceiro.example"]


# --- Alertas ---


def test_alert_text_for_each_outcome() -> None:
    exc = _http_status_error(429, "https://api.recebedor.example/v1?key=1")
    event = _event_from(exc)
    diagnosis = triage_event(event, _config())
    external = alerts.build_alert(event, "external", diagnosis=diagnosis)
    assert external["kind"] == "external" and external["severity"] == "warning"
    assert "não é bug no código" in external["text"]
    assert "key=1" not in external["text"]

    outcome = HealingOutcome(status="fixed", iterations_used=1, root_cause="divisão por zero")
    fixed = alerts.build_alert(event, "fixed", outcome=outcome, pr_url="https://gh/pr/1")
    assert "https://gh/pr/1" in fixed["text"] and fixed["action"].startswith("Revisar")

    failed = HealingOutcome(status="repro_failed", iterations_used=0)
    not_fixed = alerts.build_alert(event, "not_fixed", outcome=failed)
    assert "não conseguiu reproduzir" in not_fixed["text"]

    error = alerts.build_alert(event, "error", error="RuntimeError: docker fora")
    assert error["severity"] == "error" and "docker fora" in error["text"]


def test_notify_posts_with_token_and_records_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, Any] = {}

    def fake_post(url: str, json: dict[str, Any], headers: dict[str, str], timeout: float):
        sent.update(url=url, json=json, headers=headers)
        return httpx.Response(200)

    monkeypatch.setattr(alerts.httpx, "post", fake_post)
    monkeypatch.setenv(alerts.ALERT_URL_ENV, "https://n8n.example/webhook/repromend")
    monkeypatch.setenv(alerts.ALERT_TOKEN_ENV, "segredo-do-receptor")
    steps: list[tuple[str, dict[str, Any]]] = []

    alerts.notify({"kind": "external"}, lambda step, data: steps.append((step, data)))

    assert sent["headers"] == {"Authorization": "Bearer segredo-do-receptor"}
    assert steps == [("alert", {"sent": True, "kind": "external", "message": "enviado (HTTP 200)"})]


def test_notify_without_webhook_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(alerts.ALERT_URL_ENV, raising=False)
    steps: list[Any] = []
    alerts.notify({"kind": "fixed"}, lambda step, data: steps.append(step))
    assert steps == []


def test_webhook_failure_is_recorded_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken_post(*args: Any, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(alerts.httpx, "post", broken_post)
    monkeypatch.setenv(alerts.ALERT_URL_ENV, "https://n8n.example/webhook/x")
    steps: list[tuple[str, dict[str, Any]]] = []
    alerts.notify({"kind": "error"}, lambda step, data: steps.append((step, data)))
    assert steps[0][1]["sent"] is False


# --- Daemon: falha externa não chama o agente ---


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    scope = tmp_path / "agent-scope.yaml"
    scope.write_text(
        "version: 1\nagents:\n  - name: estoque-guardian\n"
        "    owner_paths: ['app/modules/estoque/**']\n"
        "    test_commands: {unit: 'pytest'}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "SCOPE_FILE", scope)
    monkeypatch.setattr(api, "event_store", EventStore(tmp_path / "state"))
    monkeypatch.setattr(api, "cooldown_store", CooldownStore(tmp_path / "state" / "state.db"))
    monkeypatch.delenv("REPROMEND_TOKEN", raising=False)
    return TestClient(api.app, base_url="http://127.0.0.1:8787", client=("127.0.0.1", 50000))


def test_external_event_skips_the_agent_and_alerts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_healing(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("falha externa não pode ir para o agente")

    alerted: list[dict[str, Any]] = []
    monkeypatch.setattr(api, "_heal", no_healing)
    monkeypatch.setattr(api, "notify", lambda payload, progress: alerted.append(payload))

    request = httpx.Request("GET", "https://api.recebedor.example/v1/clientes")
    exc = _raised(httpx.ReadTimeout("timed out", request=request))
    # Arquivo fora de qualquer agente: mesmo assim a triagem avisa.
    event = _event_from(exc).model_copy(update={"event_id": "ext1"})
    response = client.post("/events", json=event.model_dump(mode="json"))
    assert response.json() == {
        "status": "external",
        "service": "api.recebedor.example",
        "event_id": "ext1",
    }

    detail = client.get("/api/incidents/ext1").json()
    assert detail["status"] == "external"
    assert detail["outcome"]["outcome"]["external"]["category"] == "timeout"
    assert [p["step"] for p in detail["progress"]] == ["received", "triage"]
    assert alerted and alerted[0]["kind"] == "external"

    again = event.model_copy(update={"event_id": "ext2"})
    assert client.post("/events", json=again.model_dump(mode="json")).json()["status"] == (
        "deduplicated"
    )


def test_app_exception_with_status_attribute_is_not_external() -> None:
    class AppError(Exception):
        status = 500

    info = exception_info(_raised(AppError("regra de negócio quebrou")))
    assert info.status_code is None

    # Mesmo que um SDK antigo mande status, sem biblioteca HTTP nem URL não é terceiro.
    event = _event_with(
        ExceptionInfo(type="AppError", module="app.errors", message="falhou", status_code=503)
    )
    assert triage_event(event, _config()) is None
