# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Testes da redação defensiva aplicada na entrada comum do daemon (Item 3.5)."""

from pathlib import Path

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient

from repromend.daemon import api
from repromend.daemon.cooldown import CooldownStore
from repromend.daemon.storage import EventStore
from repromend.schemas.events import ErrorEvent, ExceptionInfo, RequestContext, StackFrame


def _rich_event(event_id: str = "evt-redacao-1") -> ErrorEvent:
    return ErrorEvent(
        event_id=event_id,
        fingerprint="fp-redacao-01",
        exception_type="ValueError",
        exception_message=(
            "Erro ao consultar https://usuario:segredo@api.ficticia.test/v1/clientes"
            "?api_key=chave_falsa_123 para cliente maria@exemplo.test CPF 123.456.789-09"
        ),
        exception_url="https://usuario:segredo@api.ficticia.test/v1/clientes?token=xyz",
        culprit_file="app/modules/estoque/service.py",
        culprit_function="consultar_cliente",
        frames=[
            StackFrame(
                filename="app/modules/estoque/service.py",
                lineno=27,
                function="consultar_cliente",
                code_line="raise ValueError(msg)",
            )
        ],
        causes=[
            ExceptionInfo(
                type="RuntimeError",
                message=(
                    "falha em https://admin:senha123@parceiro.test/hook?secret=abc "
                    "do contato joao@exemplo.test"
                ),
                url="https://admin:senha123@parceiro.test/hook?secret=abc",
            )
        ],
        request=RequestContext(
            method="POST",
            path="/api/v1/pedidos",
            query_params={"token": "tok_falso_999", "pagina": "2"},
            headers={
                "Authorization": "Bearer segredo_falso_cabecalho",
                "X-API-Key": "chave_falsa_header",
                "User-Agent": "pytest-ficticio",
            },
            body={
                "cliente": "Empresa Ficticia",
                "password": "senha_falsa_no_corpo",
                "itens": [{"sku": "A-1", "access_key": "chave_interna_falsa"}],
            },
        ),
    )


def test_sanitize_sdk_event_redacts_secrets_but_preserves_pii_in_message() -> None:
    event = _rich_event()
    cleaned = api.sanitize_incoming_event(event, external_adapter=False)

    assert cleaned.request is not None
    assert cleaned.request.headers["Authorization"] == "[REDACTED]"
    assert cleaned.request.headers["X-API-Key"] == "[REDACTED]"
    assert cleaned.request.headers["User-Agent"] == "pytest-ficticio"
    assert cleaned.request.query_params["token"] == "[REDACTED]"
    assert cleaned.request.query_params["pagina"] == "2"
    assert cleaned.request.body["password"] == "[REDACTED]"
    assert cleaned.request.body["itens"][0]["access_key"] == "[REDACTED]"
    assert cleaned.request.body["cliente"] == "Empresa Ficticia"

    # URLs perdem credenciais e query na mensagem, na exception_url e nas causas.
    assert "segredo" not in cleaned.exception_message
    assert "chave_falsa_123" not in cleaned.exception_message
    assert "https://api.ficticia.test/v1/clientes" in cleaned.exception_message
    assert cleaned.exception_url == "https://api.ficticia.test/v1/clientes"
    assert "senha123" not in cleaned.causes[0].message
    assert "secret=abc" not in cleaned.causes[0].message
    assert cleaned.causes[0].url == "https://parceiro.test/hook"

    # No SDK, dados pessoais na mensagem não são mascarados (podem reproduzir o bug).
    assert "maria@exemplo.test" in cleaned.exception_message
    assert "123.456.789-09" in cleaned.exception_message


def test_sanitize_external_adapter_event_masks_personal_data() -> None:
    event = _rich_event()
    cleaned = api.sanitize_incoming_event(event, external_adapter=True)

    assert "maria@exemplo.test" not in cleaned.exception_message
    assert "123.456.789-09" not in cleaned.exception_message
    assert "[email]" in cleaned.exception_message
    assert "[cpf]" in cleaned.exception_message
    assert "joao@exemplo.test" not in cleaned.causes[0].message
    assert "[email]" in cleaned.causes[0].message
    assert "segredo" not in cleaned.exception_message
    assert "chave_falsa_123" not in cleaned.exception_message


@pytest.mark.parametrize("external_adapter", [False, True])
def test_sanitize_incoming_event_is_idempotent(external_adapter: bool) -> None:
    once = api.sanitize_incoming_event(_rich_event(), external_adapter=external_adapter)
    twice = api.sanitize_incoming_event(once, external_adapter=external_adapter)

    assert twice.model_dump(mode="json") == once.model_dump(mode="json")


def test_post_events_redacts_before_writing_to_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    monkeypatch.setattr(api, "SCOPE_FILE", scope)
    monkeypatch.setattr(api, "event_store", store)
    monkeypatch.setattr(api, "cooldown_store", CooldownStore(tmp_path / "state" / "state.db"))
    monkeypatch.setattr(api, "_run_healing_job", lambda _ev: None)
    monkeypatch.delenv("REPROMEND_TOKEN", raising=False)

    client = TestClient(api.app, base_url="http://127.0.0.1:8787", client=("127.0.0.1", 50000))
    response = client.post("/events", json=_rich_event("evt-disco-sdk").model_dump(mode="json"))

    assert response.status_code == 202
    raw_disk = (store.events_dir / "evt-disco-sdk.json").read_text(encoding="utf-8")
    for secret in (
        "segredo_falso_cabecalho",
        "chave_falsa_header",
        "tok_falso_999",
        "senha_falsa_no_corpo",
        "chave_interna_falsa",
        "chave_falsa_123",
        "senha123",
    ):
        assert secret not in raw_disk


def test_enqueue_external_adapter_masks_pii_before_writing_to_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
    monkeypatch.setattr(api, "SCOPE_FILE", scope)
    monkeypatch.setattr(api, "event_store", store)
    monkeypatch.setattr(api, "cooldown_store", CooldownStore(tmp_path / "state" / "state.db"))
    monkeypatch.setattr(api, "_run_healing_job", lambda _ev: None)

    result = api.enqueue_error_event(
        _rich_event("evt-disco-ext"),
        BackgroundTasks(),
        external_adapter=True,
    )

    assert result["status"] == "queued"
    raw_disk = (store.events_dir / "evt-disco-ext.json").read_text(encoding="utf-8")
    assert "maria@exemplo.test" not in raw_disk
    assert "123.456.789-09" not in raw_disk
    assert "segredo_falso_cabecalho" not in raw_disk
    assert "[email]" in raw_disk
    assert "[cpf]" in raw_disk
