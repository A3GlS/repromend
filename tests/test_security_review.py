# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Regressões da revisão de segurança e bugs (cada teste falhava antes da correção)."""

import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from repromend.daemon import api
from repromend.daemon.cooldown import CooldownStore
from repromend.daemon.orchestrator.loop import raised_in_pytest_output, safe_test_filename
from repromend.daemon.sandbox.runner import SandboxRunner
from repromend.daemon.storage import EventStore
from repromend.schemas.events import MAX_FRAMES, MAX_MESSAGE_CHARS, ErrorEvent, StackFrame
from repromend.sdk.sanitizer import redact_value


def _event(**overrides: Any) -> ErrorEvent:
    data: dict[str, Any] = {
        "event_id": "evt1",
        "fingerprint": "fp",
        "exception_type": "ZeroDivisionError",
        "exception_message": "division by zero",
        "culprit_file": "app/modules/estoque/service.py",
        "culprit_function": "cobertura",
        "frames": [],
    }
    data.update(overrides)
    return ErrorEvent.model_validate(data)


# --- SDK: redação de cabeçalhos ---


def test_headers_with_hyphen_and_portuguese_keys_are_redacted() -> None:
    cleaned = redact_value(
        {
            "X-API-Key": "segredo",
            "api-key": "s2",
            "Senha": "123",
            "X-Session-Id": "abc",
            "Content-Type": "application/json",
        }
    )
    assert cleaned["X-API-Key"] == "[REDACTED]"
    assert cleaned["api-key"] == "[REDACTED]"
    assert cleaned["Senha"] == "[REDACTED]"
    assert cleaned["X-Session-Id"] == "[REDACTED]"
    assert cleaned["Content-Type"] == "application/json"


def test_extra_keys_also_match_with_hyphen() -> None:
    assert redact_value({"x-token-acesso": "t"}, {"token_acesso"}) == {
        "x-token-acesso": "[REDACTED]"
    }


# --- Evento: commit_sha e limites ---


@pytest.mark.parametrize(
    "bad", ["-c core.pager=evil", "--orphan=x", "a..b", "", "x y", "1.0+build.5"]
)
def test_commit_sha_outside_the_pattern_becomes_head(bad: str) -> None:
    # Vira HEAD em vez de recusar: recusar quebrava o SDK (ver test_sdk_never_replaces...).
    assert _event(commit_sha=bad).commit_sha == "HEAD"


@pytest.mark.parametrize("good", ["HEAD", "8dfb8d9", "a" * 40, "main", "feature/x-1.2"])
def test_commit_sha_accepts_hashes_and_refs(good: str) -> None:
    assert _event(commit_sha=good).commit_sha == good


def test_event_size_is_capped() -> None:
    frames = [StackFrame(filename=f"f{i}.py", lineno=i, function="f") for i in range(500)]
    event = _event(exception_message="x" * 50_000, frames=frames)
    assert len(event.exception_message) == MAX_MESSAGE_CHARS
    assert len(event.frames) == MAX_FRAMES
    assert event.frames[-1].filename == "f499.py"  # ficam os quadros mais internos


# --- Loop: nome do teste e prova do RED ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("test_coverage.py", "test_coverage.py"),
        ("test_x.py || true", "test_x_py____true.py"),
        ("../../etc/test_a.py", "test_a.py"),
        ("repro; rm -rf /", "test_repro__rm__rf.py"),
        ("", "test_repro.py"),
    ],
)
def test_safe_test_filename(raw: str, expected: str) -> None:
    assert safe_test_filename(raw) == expected


def test_red_needs_the_exception_raised_not_just_mentioned() -> None:
    raised = "E       ZeroDivisionError: division by zero\nFAILED t.py::t - ZeroDivisionError: x"
    assert raised_in_pytest_output(raised, "ZeroDivisionError")
    assert raised_in_pytest_output("E   app.errors.EstoqueNegativo: saldo", "EstoqueNegativo")
    assert raised_in_pytest_output("FAILED t.py::t - KeyError: 'sku'", "KeyError")

    mentioned = (
        "E       AssertionError: esperava ZeroDivisionError\n"
        "FAILED t.py::t - AssertionError: esperava ZeroDivisionError"
    )
    assert not raised_in_pytest_output(mentioned, "ZeroDivisionError")
    assert not raised_in_pytest_output("E   ZeroDivisionErrorX: y", "ZeroDivisionError")


# --- Sandbox: escrita no workspace ---


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    for args in (
        ["init", "-q"],
        ["-c", "user.name=t", "-c", "user.email=t@t", "add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    return repo


def _runner(repo: Path) -> SandboxRunner:
    runner = SandboxRunner.__new__(SandboxRunner)
    runner.repo_path = repo
    return runner


def test_patch_cannot_escape_to_a_sibling_folder(git_repo: Path, tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    # "ws-evil" começa com "ws": o startswith de string deixava passar.
    with pytest.raises(ValueError, match="fora do workspace"):
        _runner(git_repo)._prepare_workspace(workspace, "HEAD", {"../ws-evil/x.py": "boom"})
    assert not (tmp_path / "ws-evil").exists()


def test_patch_inside_workspace_is_written(git_repo: Path, tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    _runner(git_repo)._prepare_workspace(workspace, "HEAD", {"tests/test_r.py": "ok"})
    assert (workspace / "tests" / "test_r.py").read_text(encoding="utf-8") == "ok"


def test_checkout_refuses_option_like_commit(git_repo: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="commit_sha"):
        _runner(git_repo)._prepare_workspace(tmp_path / "ws", "--orphan=x", {})


# --- Cooldown: rajada de erros iguais ---


def test_burst_of_identical_errors_opens_one_incident(tmp_path: Path) -> None:
    store = CooldownStore(tmp_path / "state.db")
    barrier = threading.Barrier(16)
    accepted: list[bool] = []

    def hit() -> None:
        barrier.wait()
        accepted.append(store.should_process("fp", "estoque", 20))

    threads = [threading.Thread(target=hit) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(accepted) == 1


def test_cooldown_expires(tmp_path: Path) -> None:
    store = CooldownStore(tmp_path / "state.db")
    assert store.should_process("fp", "a", 20)
    assert not store.should_process("fp", "a", 20)
    assert store.should_process("fp", "a", 0)


# --- Daemon: entrada de eventos e fila ---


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
    monkeypatch.setattr(api, "_run_healing_job", lambda event: None)
    monkeypatch.delenv("REPROMEND_TOKEN", raising=False)
    return TestClient(api.app, base_url="http://127.0.0.1:8787", client=("127.0.0.1", 50000))


def test_reused_event_id_is_rejected(client: TestClient) -> None:
    first = _event(event_id="dup1", fingerprint="fp-a").model_dump(mode="json")
    assert client.post("/events", json=first).json()["status"] == "queued"
    again = _event(event_id="dup1", fingerprint="fp-b").model_dump(mode="json")
    assert client.post("/events", json=again).status_code == 409


def test_oversized_event_is_rejected(client: TestClient) -> None:
    huge = b'{"x": "' + b"a" * (api.MAX_EVENT_BYTES + 1) + b'"}'
    response = client.post("/events", content=huge, headers={"Content-Type": "application/json"})
    assert response.status_code == 413


def test_healing_jobs_wait_in_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = EventStore(tmp_path)
    monkeypatch.setattr(api, "event_store", store)
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(api, "_job_slots", slots)
    done = threading.Event()
    monkeypatch.setattr(api, "_heal", lambda event, progress: done.set())

    slots.acquire()  # outro ciclo ocupando a vaga
    worker = threading.Thread(target=api._run_healing_job, args=(_event(event_id="q1"),))
    worker.start()
    for _ in range(100):
        if store.read_progress("q1"):
            break
        time.sleep(0.02)
    assert [p["step"] for p in store.read_progress("q1")] == ["queued"]
    assert not done.is_set()

    slots.release()
    worker.join(timeout=5)
    assert done.is_set()
