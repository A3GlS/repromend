# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Entrada de eventos: corpo em texto, dados pessoais, payloads ruins e repetidos."""

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from repromend.daemon import api
from repromend.daemon.storage import EventStore
from repromend.sdk.middleware import ReproMendMiddleware
from repromend.sdk.sanitizer import mask_personal_data, redact_body
from tests.test_sentry_ingest import _sentry_error_payload, _sign, sentry_env

__all__ = ["sentry_env"]  # fixture reaproveitada

Env = tuple[TestClient, EventStore, list[str]]


def _client() -> TestClient:
    # raise_server_exceptions=False: um erro não tratado aparece como 500, como em produção.
    return TestClient(
        api.app,
        base_url="http://127.0.0.1:8787",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    )


def _post(payload: dict[str, Any] | bytes, signature: str | bytes | None = None) -> Any:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    headers = {
        "Sentry-Hook-Signature": signature or _sign(raw),
        "Sentry-Hook-Resource": "error",
    }
    return _client().post("/ingest/sentry", content=raw, headers=headers)  # type: ignore[arg-type]


def _saved(store: EventStore, event_id: str) -> str:
    return (store.events_dir / f"{event_id}.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("senha=abc&qtd=0", "senha=[REDACTED]&qtd=0"),
        ("user%5Bpassword%5D=abc&qtd=0", "user%5Bpassword%5D=[REDACTED]&qtd=0"),
        ("qtd=0&qtd=1&obs=a+b", "qtd=0&qtd=1&obs=a+b"),
        ("dados=%7B%22senha%22%3A%22abc%22%7D&qtd=0", "dados=[REDACTED]&qtd=0"),
        ('{"senha": "abc", "itens": [1, 2', "[REDACTED]"),
        ('--x\r\nContent-Disposition: form-data; name="senha"\r\n\r\nabc\r\n', "[REDACTED]"),
        ("quantidade inválida", "quantidade inválida"),
        ({"senha": "abc", "qtd": 0}, {"senha": "[REDACTED]", "qtd": 0}),
        (None, None),
    ],
)
def test_text_bodies_lose_their_secrets(body: Any, expected: Any) -> None:
    assert redact_body(body) == expected
    assert redact_body(redact_body(body)) == expected


def test_sdk_redacts_form_bodies_with_the_apps_own_fields() -> None:
    middleware = ReproMendMiddleware(lambda *_: None, redact_fields=["matricula"])
    scope = {"type": "http", "method": "POST", "path": "/login", "headers": []}
    event = middleware._build_event(ValueError("x"), scope, b"senha=abc&matricula=77&qtd=0")
    assert event.request is not None
    assert event.request.body == "senha=[REDACTED]&matricula=[REDACTED]&qtd=0"


@pytest.mark.parametrize("data", ["senha=segredo_falso&q=0", '{"senha": "segredo_falso", "q": '])
def test_sentry_text_body_secrets_never_reach_the_disk(sentry_env: Env, data: str) -> None:
    assert _post(_sentry_error_payload(event_id="evt1", data=data)).status_code == 202
    assert "segredo_falso" not in _saved(sentry_env[1], "evt1")


@pytest.mark.parametrize(
    "data",
    [
        {"contato": {"emails": ["ana@exemplo.test"]}},
        "contato=ana%40exemplo.test",
        "falar com ana@exemplo.test",
    ],
)
def test_sentry_request_is_masked(sentry_env: Env, data: Any) -> None:
    payload = _sentry_error_payload(event_id="evt1", data=data, query_string="de=ana@exemplo.test")
    payload["data"]["error"]["request"]["url"] = "https://x.test/clientes/ana@exemplo.test"
    assert _post(payload).status_code == 202
    saved = _saved(sentry_env[1], "evt1")
    assert "exemplo.test" not in saved and "[email]" in saved


def test_long_texts_do_not_freeze_the_daemon(sentry_env: Env) -> None:
    long_text = "a" * 2_000_000
    started = time.perf_counter()
    assert mask_personal_data(long_text) == long_text
    payload = _sentry_error_payload(
        event_id="evt1", data=long_text, causes=[{"type": "X", "value": long_text}]
    )
    assert _post(payload).status_code == 202
    assert time.perf_counter() - started < 20  # antes, horas
    event = sentry_env[1].load_event("evt1")
    assert len(event.causes[0].message) == 8_000


@pytest.mark.parametrize(
    ("release", "commit"),
    [
        ("backend@20261215", "HEAD"),
        ("1234567", "HEAD"),
        ("backend@a1b2c3d", "a1b2c3d"),
        ("1" * 40, "1" * 40),
    ],
)
def test_build_number_is_not_a_commit(sentry_env: Env, release: str, commit: str) -> None:
    assert _post(_sentry_error_payload(event_id="evt1", release=release)).status_code == 202
    assert sentry_env[1].load_event("evt1").commit_sha == commit


def test_invalid_unicode_is_refused_without_leaving_a_file(sentry_env: Env) -> None:
    _, store, _ = sentry_env
    payload = _sentry_error_payload(event_id="evt1", exc_value="quebrado \ud800")
    assert _post(payload).status_code == 422
    assert list(store.events_dir.iterdir()) == []
    # A recusa vem antes do cooldown: o mesmo erro, agora legível, entra.
    assert _post(_sentry_error_payload(event_id="evt2")).json()["status"] == "queued"


def test_malformed_url_still_records_the_error(sentry_env: Env) -> None:
    payload = _sentry_error_payload(event_id="evt1")
    payload["data"]["error"]["request"]["url"] = "http://[quebrada/x"
    assert _post(payload).json()["status"] == "queued"


def test_deeply_nested_json_is_422(sentry_env: Env) -> None:
    assert _post(b'{"data":' + b"[" * 200_000).status_code == 422
    nested: Any = "x"
    for _ in range(600):
        nested = {"a": nested}
    assert _post(_sentry_error_payload(event_id="evt1", data=nested)).status_code in (202, 422)


def test_repeated_event_is_not_an_error(sentry_env: Env) -> None:
    payload = _sentry_error_payload(event_id="evt1")
    assert _post(payload).json()["status"] == "queued"
    again = _post(payload)
    assert (again.status_code, again.json()) == (202, {"status": "duplicate", "event_id": "evt1"})
    assert sentry_env[2] == ["evt1"]


def test_non_ascii_signature_is_401(sentry_env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _post(_sentry_error_payload(), signature="é".encode("latin-1")).status_code == 401
    monkeypatch.setenv("REPROMEND_GITHUB_WEBHOOK_SECRET", "segredo-falso")
    headers = {"X-Hub-Signature-256": "é".encode("latin-1")}
    response = _client().post("/webhooks/github", content=b"{}", headers=headers)  # type: ignore[arg-type]
    assert response.status_code == 401


def test_event_that_does_not_serialize_leaves_no_empty_file(tmp_path: Path) -> None:
    store = EventStore(tmp_path)
    event = api.ErrorEvent(
        event_id="evt1",
        fingerprint="f",
        exception_type="E",
        exception_message="\ud800",
        culprit_file="a.py",
        culprit_function="f",
        frames=[],
    )
    with pytest.raises(ValueError):
        store.save_event(event)
    assert not store.has_event("evt1")
