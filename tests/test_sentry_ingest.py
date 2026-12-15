# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Testes do adaptador Sentry (`ingest/sentry_adapter.py`) e da rota `POST /ingest/sentry`."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from repromend.daemon import api
from repromend.daemon.cooldown import CooldownStore
from repromend.daemon.ingest import (
    MalformedPayloadError,
    SentryAdapter,
    TelemetryAdapter,
    verify_sentry_signature,
)
from repromend.daemon.storage import EventStore
from repromend.sdk.sanitizer import build_fingerprint

FAKE_SECRET = "segredo_falso_sentry_webhook_teste"


def _sign(raw_body: bytes, secret: str = FAKE_SECRET) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def _sentry_error_payload(
    *,
    event_id: str = "bb78c1407cea4519aa397afc059c793d",
    filename: str = "app/modules/estoque/service.py",
    function: str = "calcular_cobertura",
    exc_type: str = "ZeroDivisionError",
    exc_value: str = "division by zero para cliente ana@exemplo.test",
    release: str | None = "erp-ficticio@a1b2c3d4e5f6",
    environment: str | None = "production",
    headers: Any = None,
    query_string: Any = "token=tok_falso_query&lote=A1",
    data: Any = '{"password": "senha_falsa_body", "quantidade": 0}',
    extra_frames: list[dict[str, Any]] | None = None,
    causes: list[dict[str, Any]] | None = None,
    resource_key: str = "error",
) -> dict[str, Any]:
    frames: list[dict[str, Any]] = [
        {
            "filename": "/usr/local/lib/python3.12/site-packages/starlette/routing.py",
            "function": "handle",
            "lineno": 71,
            "in_app": False,
        },
        {
            "filename": filename,
            "function": function,
            "lineno": 42,
            "context_line": "return saldo / media_diaria",
            "in_app": True,
        },
    ]
    if extra_frames:
        frames.extend(extra_frames)
    values = list(causes or [])
    values.append(
        {
            "type": exc_type,
            "value": exc_value,
            "module": "builtins",
            "stacktrace": {"frames": frames},
        }
    )
    req_headers = (
        headers
        if headers is not None
        else [
            ["Authorization", "Bearer segredo_falso_cabecalho_sentry"],
            ["X-API-Key", "chave_falsa_api_sentry"],
            ["User-Agent", "cliente-ficticio/1.0"],
        ]
    )
    event_obj: dict[str, Any] = {
        "event_id": event_id,
        "datetime": "2026-08-19T20:58:37.391000Z",
        "environment": environment,
        "release": release,
        "exception": {"values": values},
        "request": {
            "method": "POST",
            "url": "https://api.ficticia.test/estoque/cobertura?api_key=chave_url_falsa",
            "query_string": query_string,
            "headers": req_headers,
            "data": data,
        },
    }
    return {
        "action": "created" if resource_key == "error" else "triggered",
        "data": {resource_key: event_obj},
    }


@pytest.fixture
def sentry_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, EventStore, list[str]]:
    scope = tmp_path / "agent-scope.yaml"
    scope.write_text(
        "version: 1\n"
        "agents:\n"
        "  - name: estoque-guardian\n"
        "    owner_paths: ['app/modules/estoque/**']\n"
        "    test_commands: {unit: 'pytest'}\n",
        encoding="utf-8",
    )
    store = EventStore(tmp_path / "state")
    started: list[str] = []
    monkeypatch.setattr(api, "SCOPE_FILE", scope)
    monkeypatch.setattr(api, "event_store", store)
    monkeypatch.setattr(api, "cooldown_store", CooldownStore(tmp_path / "state" / "state.db"))
    monkeypatch.setattr(api, "_run_healing_job", lambda event: started.append(event.event_id))
    monkeypatch.setattr(
        api,
        "_run_external_job",
        lambda event, _diag, _agent: started.append(f"external:{event.event_id}"),
    )
    monkeypatch.setenv("REPROMEND_SENTRY_WEBHOOK_SECRET", FAKE_SECRET)
    monkeypatch.delenv("REPROMEND_TOKEN", raising=False)
    client = TestClient(api.app, base_url="http://127.0.0.1:8787", client=("127.0.0.1", 50000))
    return client, store, started


def _post_sentry(
    client: TestClient,
    payload: dict[str, Any] | bytes,
    *,
    signature: str | None = None,
    auto_sign: bool = True,
    resource: str | None = "error",
) -> Any:
    raw = (
        payload
        if isinstance(payload, bytes)
        else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    )
    headers = {"Content-Type": "application/json"}
    if resource is not None:
        headers["Sentry-Hook-Resource"] = resource
    if signature is not None:
        headers["Sentry-Hook-Signature"] = signature
    elif auto_sign:
        headers["Sentry-Hook-Signature"] = _sign(raw)
    return client.post("/ingest/sentry", content=raw, headers=headers)


# --- Autenticação, limites e rota HTTP ---


def test_sentry_disabled_without_secret_returns_404(
    sentry_env: tuple[TestClient, EventStore, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, started = sentry_env
    monkeypatch.delenv("REPROMEND_SENTRY_WEBHOOK_SECRET", raising=False)

    response = _post_sentry(client, _sentry_error_payload())

    assert response.status_code == 404
    assert started == []


def test_sentry_missing_or_wrong_signature_returns_401(
    sentry_env: tuple[TestClient, EventStore, list[str]],
) -> None:
    client, _, started = sentry_env
    payload = _sentry_error_payload()

    missing = _post_sentry(client, payload, auto_sign=False)
    wrong = _post_sentry(client, payload, signature="0" * 64)

    assert missing.status_code == 401
    assert wrong.status_code == 401
    assert started == []


def test_sentry_oversized_body_returns_413(
    sentry_env: tuple[TestClient, EventStore, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, started = sentry_env
    monkeypatch.setattr(api, "MAX_WEBHOOK_BYTES", 256)
    big_raw = b'{"data": "' + (b"x" * 512) + b'"}'

    response = _post_sentry(client, big_raw)

    assert response.status_code == 413
    assert started == []


def test_sentry_valid_signature_queues_event_and_redacts_secrets_from_disk(
    sentry_env: tuple[TestClient, EventStore, list[str]],
) -> None:
    client, store, started = sentry_env
    payload = _sentry_error_payload(
        event_id="evt-sentry-ok-1",
        exc_value=(
            "falha em https://user:senha_url@parceiro.test/api?secret=segredo_url "
            "para ana@exemplo.test CPF 123.456.789-09"
        ),
        causes=[
            {
                "type": "RuntimeError",
                "module": "app.db",
                "value": "causa em https://adm:pw@db.test/q?token=segredo_causa",
            }
        ],
    )

    response = _post_sentry(client, payload)

    assert response.status_code == 202
    assert response.json() == {
        "status": "queued",
        "agent": "estoque-guardian",
        "event_id": "evt-sentry-ok-1",
    }
    assert started == ["evt-sentry-ok-1"]

    saved_raw = (store.events_dir / "evt-sentry-ok-1.json").read_text(encoding="utf-8")
    for secret in (
        "segredo_falso_cabecalho_sentry",
        "chave_falsa_api_sentry",
        "tok_falso_query",
        "chave_url_falsa",
        "senha_falsa_body",
        "senha_url",
        "segredo_url",
        "segredo_causa",
        "ana@exemplo.test",
        "123.456.789-09",
    ):
        assert secret not in saved_raw

    saved = store.load_event("evt-sentry-ok-1")
    assert saved.culprit_file == "app/modules/estoque/service.py"
    assert saved.culprit_function == "calcular_cobertura"
    assert saved.commit_sha == "a1b2c3d4e5f6"
    assert saved.fingerprint == build_fingerprint(
        "ZeroDivisionError", "app/modules/estoque/service.py", "calcular_cobertura"
    )
    assert "[email]" in saved.exception_message
    assert "[cpf]" in saved.exception_message
    assert saved.request is not None
    assert saved.request.headers["Authorization"] == "[REDACTED]"
    assert saved.request.headers["X-API-Key"] == "[REDACTED]"
    assert saved.request.query_params["token"] == "[REDACTED]"
    assert saved.request.query_params["api_key"] == "[REDACTED]"
    assert saved.request.body["password"] == "[REDACTED]"
    assert len(saved.causes) == 1
    assert saved.causes[0].type == "RuntimeError"


def test_sentry_event_alert_resource_is_accepted(
    sentry_env: tuple[TestClient, EventStore, list[str]],
) -> None:
    client, _, started = sentry_env
    payload = _sentry_error_payload(event_id="evt-sentry-alert-1", resource_key="event")

    response = _post_sentry(client, payload, resource="event_alert")

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert started == ["evt-sentry-alert-1"]


@pytest.mark.parametrize(
    ("resource", "payload"),
    [
        ("issue", {"action": "created", "data": {"issue": {"id": "123"}}}),
        ("installation", {"action": "created", "data": {"installation": {"uuid": "abc"}}}),
        ("metric_alert", {"action": "critical", "data": {"metric_alert": {"id": "1"}}}),
        (None, {"action": "created", "data": {"issue": {"id": "456"}}}),
        (
            "error",
            {"action": "created", "data": {"error": {"event_id": "evt-msg", "message": "oi"}}},
        ),
        (
            "error",
            {
                "action": "created",
                "data": {"error": {"event_id": "evt-empty", "exception": {"values": []}}},
            },
        ),
        (
            "error",
            {
                "action": "created",
                "data": {
                    "error": {
                        "event_id": "evt-nostack",
                        "exception": {"values": [{"type": "ValueError", "value": "sem frames"}]},
                    }
                },
            },
        ),
    ],
)
def test_sentry_ignored_events_return_202_ignored(
    sentry_env: tuple[TestClient, EventStore, list[str]],
    resource: str | None,
    payload: dict[str, Any],
) -> None:
    client, store, started = sentry_env

    response = _post_sentry(client, payload, resource=resource)

    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    assert started == []
    assert list(store.events_dir.glob("*.json")) == []


@pytest.mark.parametrize(
    "bad_filename",
    [
        "/etc/passwd",
        "/app/modules/estoque/service.py",
        "../../etc/passwd",
        "app/modules/estoque/../../../../etc/passwd",
        "C:\\Windows\\System32\\evil.py",
    ],
)
def test_sentry_unsafe_paths_never_match_any_agent(
    sentry_env: tuple[TestClient, EventStore, list[str]],
    bad_filename: str,
) -> None:
    client, store, started = sentry_env
    payload = _sentry_error_payload(
        event_id="evt-unsafe-path",
        filename=bad_filename,
    )

    response = _post_sentry(client, payload)

    assert response.status_code == 202
    assert response.json() == {"status": "ignored", "reason": "file_outside_any_agent_scope"}
    assert started == []
    assert list(store.events_dir.glob("*.json")) == []


@pytest.mark.parametrize(
    ("raw_or_payload", "resource"),
    [
        (b"\xff\xfe", "error"),
        (b"{json quebrado", "error"),
        (b'["lista", "nao", "objeto"]', "error"),
        ({}, "error"),
        ({"data": "invalido"}, "error"),
        ({"data": {"error": "nao-dict"}}, "error"),
        ({"data": {"event": "nao-dict"}}, "event_alert"),
        ({"data": {"desconhecido": {}}}, None),
        ({"data": {"error": {"exception": "nao-dict"}}}, "error"),
        ({"data": {"error": {"exception": {"values": "nao-lista"}}}}, "error"),
        ({"data": {"error": {"exception": {"values": [{"stacktrace": "nao-dict"}]}}}}, "error"),
        (
            {
                "data": {
                    "error": {"exception": {"values": [{"stacktrace": {"frames": "nao-lista"}}]}}
                }
            },
            "error",
        ),
        (
            {
                "data": {
                    "error": {
                        "event_id": "../fuga",
                        "exception": {
                            "values": [
                                {
                                    "type": "ValueError",
                                    "stacktrace": {"frames": [{"filename": "a.py"}]},
                                }
                            ]
                        },
                    }
                }
            },
            "error",
        ),
        (
            {
                "data": {
                    "error": {
                        "event_id": "evt-sem-tipo",
                        "exception": {
                            "values": [{"stacktrace": {"frames": [{"filename": "a.py"}]}}]
                        },
                    }
                }
            },
            "error",
        ),
    ],
)
def test_sentry_malformed_payloads_return_422_never_500(
    sentry_env: tuple[TestClient, EventStore, list[str]],
    raw_or_payload: dict[str, Any] | bytes,
    resource: str | None,
) -> None:
    client, _, started = sentry_env

    response = _post_sentry(client, raw_or_payload, resource=resource)

    assert response.status_code == 422
    detail = response.json().get("detail", "")
    assert isinstance(detail, str) and 0 < len(detail) < 120
    assert started == []


# --- Conversão e detalhes do SentryAdapter ---


def test_adapter_conforms_to_protocol_and_signature_helper() -> None:
    adapter: TelemetryAdapter = SentryAdapter()
    assert adapter.name == "sentry"
    raw = b'{"ok":true}'
    assert verify_sentry_signature(FAKE_SECRET, raw, _sign(raw))
    assert not verify_sentry_signature(FAKE_SECRET, raw, None)
    assert not verify_sentry_signature(FAKE_SECRET, raw, "errada")


def test_adapter_selects_last_app_frame_and_handles_release_and_timestamp() -> None:
    adapter = SentryAdapter()
    payload = _sentry_error_payload(
        event_id="evt-frames-1",
        filename="./app/modules/estoque/first.py",
        function="primeiro",
        release="v1.4.2",
        environment=None,
        headers={"X-Custom": "ok", "Authorization": "Bearer abc"},
        query_string={"page": "1", "secret": "xyz"},
        data={"plain": True},
        extra_frames=[
            {
                "filename": "app/modules/estoque/service.py",
                "function": "ultimo_da_app",
                "lineno": 99,
                "in_app": True,
            },
            {
                "abs_path": "/venv/lib/python3.12/site-packages/httpx/_client.py",
                "function": "send",
                "lineno": 12,
                "in_app": False,
            },
        ],
    )
    payload["data"]["error"].pop("datetime")
    payload["data"]["error"]["timestamp"] = 1_750_000_000.0

    event = adapter.parse_event(payload, headers={"Sentry-Hook-Resource": "error"})

    assert event is not None
    assert event.culprit_file == "app/modules/estoque/service.py"
    assert event.culprit_function == "ultimo_da_app"
    assert event.commit_sha == "HEAD"
    assert event.environment == "staging"
    assert event.timestamp == datetime.fromtimestamp(1_750_000_000.0, tz=UTC)
    assert event.frames[-1].filename == "<external>/httpx/_client.py"


def test_adapter_handles_implicit_app_frames_and_external_only_stack() -> None:
    adapter = SentryAdapter()
    # Sem in_app explícito: escolhe o último quadro que não é site-packages.
    payload = {
        "data": {
            "error": {
                "event_id": "evt-implicit-1",
                "release": "0123456789abcdef",
                "datetime": "2026-08-19T12:00:00",
                "exception": {
                    "values": [
                        {
                            "type": "KeyError",
                            "value": "'id'",
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "app/modules/estoque/repo.py",
                                        "function": "buscar",
                                    },
                                    {
                                        "filename": "/opt/venv/site-packages/urllib3/pool.py",
                                        "function": "urlopen",
                                    },
                                ]
                            },
                        }
                    ]
                },
            }
        }
    }
    event = adapter.parse_event(payload)
    assert event is not None
    assert event.culprit_file == "app/modules/estoque/repo.py"
    assert event.commit_sha == "0123456789abcdef"
    assert event.timestamp.tzinfo == UTC
    assert event.request is None

    # Só quadros externos (in_app=False): culprit_file começa com '/' e não casa com agente.
    ext_only = {
        "data": {
            "error": {
                "event_id": "evt-ext-only",
                "exception": {
                    "values": [
                        {
                            "type": "ReadTimeout",
                            "module": "httpx",
                            "value": "timed out",
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "httpx/_client.py",
                                        "function": "send",
                                        "in_app": False,
                                    }
                                ]
                            },
                        }
                    ]
                },
            }
        }
    }
    ext_event = adapter.parse_event(ext_only)
    assert ext_event is not None
    assert ext_event.culprit_file.startswith("/")


def _set_frame(event: dict[str, Any], key: str, value: Any) -> None:
    event["exception"]["values"][0]["stacktrace"]["frames"][0][key] = value


@pytest.mark.parametrize(
    "mutator",
    [
        lambda e: e["exception"]["values"][0]["stacktrace"]["frames"].append("invalido"),
        lambda e: _set_frame(e, "filename", 123),
        lambda e: _set_frame(e, "function", 123),
        lambda e: _set_frame(e, "lineno", True),
        lambda e: _set_frame(e, "context_line", 456),
        lambda e: _set_frame(e, "in_app", "sim"),
        lambda e: e["exception"]["values"][0].__setitem__("value", 999),
        lambda e: e["exception"]["values"][0].__setitem__("module", 999),
        lambda e: e.__setitem__("release", 12345),
        lambda e: e.__setitem__("environment", 12345),
        lambda e: e.__setitem__("datetime", "data-que-nao-existe"),
        lambda e: e.__setitem__("datetime", True),
        lambda e: e.__setitem__("datetime", ["lista"]),
        lambda e: e.__setitem__("request", "nao-dict"),
        lambda e: e["request"].__setitem__("method", 123),
        lambda e: e["request"].__setitem__("url", 123),
        lambda e: e["request"].__setitem__("headers", "nao-mapa"),
        lambda e: e["request"].__setitem__("headers", [["so-uma-chave"]]),
        lambda e: e["request"].__setitem__("query_string", 123),
        lambda e: e["exception"]["values"].insert(0, {"type": 123}),
        lambda e: e["exception"]["values"].insert(0, {"type": "Err", "value": 123}),
        lambda e: e["exception"]["values"].insert(0, {"type": "Err", "module": 123}),
    ],
)
def test_adapter_rejects_malformed_nested_fields(mutator: Any) -> None:
    adapter = SentryAdapter()
    payload = _sentry_error_payload()
    mutator(payload["data"]["error"])

    with pytest.raises(MalformedPayloadError):
        adapter.parse_event(payload, headers={"Sentry-Hook-Resource": "error"})


def test_sentry_external_outage_is_triaged(
    sentry_env: tuple[TestClient, EventStore, list[str]],
) -> None:
    client, _, started = sentry_env
    payload = {
        "action": "created",
        "data": {
            "error": {
                "event_id": "evt-sentry-ext-timeout",
                "exception": {
                    "values": [
                        {
                            "type": "ReadTimeout",
                            "module": "httpx",
                            "value": "timed out calling https://parceiro.ficticio.test/api?key=abc",
                            "stacktrace": {
                                "frames": [
                                    {
                                        "filename": "/venv/site-packages/httpx/_client.py",
                                        "function": "send",
                                        "in_app": False,
                                    }
                                ]
                            },
                        }
                    ]
                },
            }
        },
    }

    response = _post_sentry(client, payload)

    assert response.status_code == 202
    assert response.json()["status"] == "external"
    assert started == ["external:evt-sentry-ext-timeout"]
