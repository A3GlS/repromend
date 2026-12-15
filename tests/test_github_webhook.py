# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Testes da rota `POST /webhooks/github` e do fluxo proativo em segundo plano."""

import hashlib
import hmac
import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from repromend.daemon import api
from repromend.daemon.proactive import auditor as proactive_auditor
from repromend.daemon.settings import SettingsStore
from repromend.schemas.proactive import PRChangeSet, ProactiveFinding, ProactiveReport

SECRET = "segredo-webhook-teste-0001"


def _sign(body: bytes, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _pr_payload(
    *,
    action: str = "opened",
    pr_number: int = 23,
    base_sha: str = "1" * 40,
    head_sha: str = "2" * 40,
) -> bytes:
    data = {
        "action": action,
        "number": pr_number,
        "repository": {"full_name": "dono/app"},
        "pull_request": {
            "number": pr_number,
            "title": "Ajusta regra de estoque",
            "base": {"sha": base_sha},
            "head": {"sha": head_sha},
        },
    }
    return json.dumps(data).encode("utf-8")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(api.GITHUB_WEBHOOK_SECRET_ENV, SECRET)
    monkeypatch.setenv("REPROMEND_TOKEN", "tok-daemon-com-mais-de-16-caracteres")
    monkeypatch.setattr(api, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(api, "settings", SettingsStore(tmp_path / "state" / "settings.json"))
    # Usa IP não-loopback e sem token do daemon para provar que a rota não usa require_access.
    return TestClient(api.app, base_url="http://127.0.0.1:8787", client=("198.51.100.10", 40000))


def test_webhook_disabled_returns_404_without_secret(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(api.GITHUB_WEBHOOK_SECRET_ENV, raising=False)
    body = _pr_payload()
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "ping",
            "X-Hub-Signature-256": _sign(body),
        },
    )
    assert response.status_code == 404


def test_webhook_missing_signature_returns_401(client: TestClient) -> None:
    body = _pr_payload()
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={"Content-Type": "application/json", "X-GitHub-Event": "pull_request"},
    )
    assert response.status_code == 401


def test_webhook_wrong_signature_returns_401(client: TestClient) -> None:
    body = _pr_payload()
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": _sign(body, secret="segredo-errado"),
        },
    )
    assert response.status_code == 401


def test_webhook_ping_returns_200(client: TestClient) -> None:
    body = json.dumps({"zen": "Keep it simple"}).encode("utf-8")
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "ping",
            "X-Hub-Signature-256": _sign(body),
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.parametrize(
    ("event_name", "action"),
    [
        ("pull_request", "closed"),
        ("pull_request", "labeled"),
        ("push", "opened"),
    ],
)
def test_webhook_ignored_events_and_actions_return_202_ignored(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    event_name: str,
    action: str,
) -> None:
    called = False

    def fail_if_called(**kwargs: Any) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(api, "_run_proactive_job", fail_if_called)
    body = _pr_payload(action=action)
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": event_name,
            "X-Hub-Signature-256": _sign(body),
        },
    )
    assert response.status_code == 202
    assert response.json() == {"status": "ignored"}
    assert called is False


def test_webhook_rejects_body_larger_than_5mb_with_413(client: TestClient) -> None:
    huge = b'{"x":"' + b"a" * (api.MAX_WEBHOOK_BYTES + 1) + b'"}'
    response = client.post(
        "/webhooks/github",
        content=huge,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": _sign(huge),
        },
    )
    assert response.status_code == 413


@pytest.mark.parametrize("action", ["opened", "synchronize", "reopened"])
def test_webhook_valid_pr_queues_background_job(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    received: list[dict[str, Any]] = []
    monkeypatch.setattr(api, "_run_proactive_job", lambda **kwargs: received.append(kwargs))

    body = _pr_payload(action=action, pr_number=77)
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": _sign(body),
        },
    )
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert len(received) == 1
    assert received[0]["pr_number"] == 77
    assert received[0]["repo_full_name"] == "dono/app"


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.name=teste",
        "-c",
        "user.email=teste@exemplo.local",
        "commit",
        "-q",
        "-m",
        message,
    )
    return _git(repo, "rev-parse", "HEAD")


def test_webhook_background_fetches_audits_saves_report_and_respects_trigger_on_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "app" / "estoque").mkdir(parents=True)
    (repo / "app" / "pedidos").mkdir(parents=True)
    (repo / "app" / "estoque" / "service.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "app" / "pedidos" / "routes.py").write_text("y = 1\n", encoding="utf-8")
    scope = repo / "agent-scope.yaml"
    scope.write_text(
        "version: 1\n"
        "agents:\n"
        "  - name: estoque\n"
        "    owner_paths: ['app/estoque/**']\n"
        "    test_commands: {unit: 'pytest'}\n"
        "    proactive: {enabled: true, trigger_on_pr: true}\n"
        "  - name: pedidos\n"
        "    owner_paths: ['app/pedidos/**']\n"
        "    test_commands: {unit: 'pytest'}\n"
        "    proactive: {enabled: true, trigger_on_pr: false}\n",
        encoding="utf-8",
    )
    base_sha = _commit(repo, "base")

    _git(repo, "checkout", "-q", "-b", "feat/pr")
    (repo / "app" / "estoque" / "service.py").write_text("x = -1\n", encoding="utf-8")
    (repo / "app" / "pedidos" / "routes.py").write_text("y = 2\n", encoding="utf-8")
    head_sha = _commit(repo, "pr")

    state_dir = tmp_path / "state"
    monkeypatch.setattr(api, "REPO_PATH", repo)
    monkeypatch.setattr(api, "SCOPE_FILE", scope)
    monkeypatch.setattr(api, "STATE_DIR", state_dir)
    store = SettingsStore(state_dir / "settings.json")
    # Chave e URL salvas pelo painel, não no ambiente: precisam chegar ao orquestrador.
    store.update({"llm_api_key": "chave-falsa-do-painel", "llm_api_base": "http://llm.local"})
    monkeypatch.setattr(api, "settings", store)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    fetched: list[str] = []
    monkeypatch.setattr(api, "_git_fetch_commit", lambda rp, sha: fetched.append(sha))

    audited: list[str] = []
    orchestrators: list[Any] = []

    def fake_audit(changeset: PRChangeSet, *args: Any, **kwargs: Any) -> ProactiveReport:
        audited.append(changeset.agent_name)
        orchestrators.append(kwargs.get("orchestrator"))
        return ProactiveReport(
            agent_name=changeset.agent_name,
            base_sha=changeset.base_sha,
            head_sha=changeset.head_sha,
            pr_number=changeset.pr_number,
            status="findings",
            summary="Achado de teste.",
            findings=[
                ProactiveFinding(
                    kind="edge_case",
                    title="Valor negativo",
                    file="app/estoque/service.py",
                    evidence="AssertionError",
                )
            ],
            tests_tried=1,
            tests_discarded=0,
        )

    monkeypatch.setattr(proactive_auditor, "audit_changeset", fake_audit)
    # O SandboxRunner de verdade conecta no Docker ao ser criado; a suíte roda sem Docker.
    monkeypatch.setattr(api, "SandboxRunner", lambda *_args, **_kwargs: object())

    api._run_proactive_job(
        base_sha=base_sha,
        head_sha=head_sha,
        pr_number=55,
        repo_full_name="dono/app",
        title="PR teste",
    )

    assert fetched == [head_sha, base_sha]
    # pedidos tem trigger_on_pr=false, então só estoque é auditado pelo webhook.
    assert audited == ["estoque"]
    assert orchestrators[0].api_key == "chave-falsa-do-painel"
    assert orchestrators[0].api_base == "http://llm.local"
    report_file = state_dir / "proactive" / f"55-{head_sha[:12]}-estoque.json"
    assert report_file.is_file()
    saved = json.loads(report_file.read_text(encoding="utf-8"))
    assert saved["agent_name"] == "estoque"
    assert saved["status"] == "findings"
    assert (state_dir / "pr_drafts" / "proactive_55_estoque.md").is_file()


def test_proactive_job_waits_for_job_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(api, "_job_slots", slots)
    ran = threading.Event()
    monkeypatch.setattr(api, "_audit_pr_background", lambda **kwargs: ran.set())

    slots.acquire()
    worker = threading.Thread(
        target=api._run_proactive_job,
        kwargs={
            "base_sha": "1" * 40,
            "head_sha": "2" * 40,
            "pr_number": 10,
            "repo_full_name": "dono/app",
            "title": "teste",
        },
    )
    worker.start()
    time.sleep(0.05)
    assert not ran.is_set()

    slots.release()
    worker.join(timeout=5)
    assert ran.is_set()


def test_webhook_ignores_pr_from_other_repository(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # O mesmo segredo pode estar em outro repositório; o daemon só cuida do configurado.
    api.settings.update({"github_repo": "outro/projeto"})
    received: list[dict[str, Any]] = []
    monkeypatch.setattr(api, "_run_proactive_job", lambda **kwargs: received.append(kwargs))

    body = _pr_payload()
    response = client.post(
        "/webhooks/github",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": _sign(body),
        },
    )

    assert response.status_code == 202
    assert response.json()["status"] == "ignored"
    assert received == []
