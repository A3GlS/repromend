# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Regressões da segunda checagem (cada teste falhava antes da correção)."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from repromend.daemon.orchestrator.loop import (
    HealingOrchestrator,
    PatchProposal,
    ReproTestProposal,
    raised_in_pytest_output,
)
from repromend.daemon.orchestrator.untrusted import md_text
from repromend.daemon.scope.ast_mapper import ScopeContextBundle
from repromend.schemas.config import AgentScopeConfig, SandboxConfig, TestCommandsConfig
from repromend.schemas.events import CommandExecution, ErrorEvent, SandboxResult
from repromend.sdk.middleware import ReproMendMiddleware


class _AppError(Exception):
    pass


def test_sdk_never_replaces_the_application_exception() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        raise _AppError("falhou")

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Any) -> None:
        return None

    scope = {"type": "http", "method": "GET", "path": "/x", "headers": [], "query_string": b""}
    # Versão fora do padrão de ref do git: antes, virava ValidationError no lugar do erro.
    middleware = ReproMendMiddleware(
        app, daemon_url="http://127.0.0.1:9/events", commit_sha="1.0+build.5", enabled=True
    )
    with pytest.raises(_AppError):
        asyncio.run(middleware(scope, receive, send))


PRINTED_THEN_ASSERT = """F
=================================== FAILURES ===================================
____________________________________ test_r ____________________________________
    def test_r():
        print("E   ZeroDivisionError: division by zero")
        print("FAILED t.py::t - ZeroDivisionError: x")
>       assert False
E       assert False
----------------------------- Captured stdout call -----------------------------
E   ZeroDivisionError: division by zero
FAILED t.py::t - ZeroDivisionError: x
=========================== short test summary info ============================
FAILED tests/test_r.py::test_r - assert False
1 failed in 0.01s"""

ASSERT_MESSAGE = """E       AssertionError: a - ZeroDivisionError: x
FAILED tests/test_r.py::test_r - AssertionError: a - ZeroDivisionError: x"""

REAL_RED = """    def test_r():
>       cobertura(0)
E       ZeroDivisionError: division by zero
----------------------------- Captured stdout call -----------------------------
calculando
=========================== short test summary info ============================
FAILED tests/test_r.py::test_r - ZeroDivisionError: division by zero"""


def test_red_ignores_what_the_test_prints_or_puts_in_messages() -> None:
    assert not raised_in_pytest_output(PRINTED_THEN_ASSERT, "ZeroDivisionError")
    assert not raised_in_pytest_output(ASSERT_MESSAGE, "ZeroDivisionError")
    assert raised_in_pytest_output(REAL_RED, "ZeroDivisionError")


def test_bare_urls_do_not_become_links() -> None:
    text = md_text("veja https://evil.example/login e www.evil.example")
    assert "`https://evil.example/login`" in text and "`www.evil.example`" in text


class _Runner:
    def __init__(self, repo_path: Path) -> None:
        self.repo_path = repo_path
        self.patches: list[dict[str, str]] = []
        self.calls = 0

    def run_validation(self, **kwargs: Any) -> SandboxResult:
        self.calls += 1
        self.patches.append(kwargs["patches"])
        if self.calls == 1:
            run = CommandExecution(
                command="pytest",
                exit_code=1,
                stdout="E       ZeroDivisionError: division by zero",
                stderr="",
                duration_seconds=0,
            )
            return SandboxResult(run_id="r", success=False, failed_stage="repro", executions=[run])
        run = CommandExecution(
            command="pytest", exit_code=0, stdout="", stderr="", duration_seconds=0
        )
        return SandboxResult(run_id="g", success=True, executions=[run])


def test_repro_test_never_overwrites_an_existing_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    existing = repo / "tests" / "regressions" / "test_cobertura.py"
    existing.parent.mkdir(parents=True)
    existing.write_text("# teste de outro incidente", encoding="utf-8")
    runner = _Runner(repo)
    orchestrator = HealingOrchestrator(model="mock", runner=runner, state_dir=tmp_path)  # type: ignore[arg-type]
    answers = iter(
        [
            ReproTestProposal(
                test_filename="test_cobertura.py",
                test_code="def test_r():\n    assert False\n",
                rationale="r",
            ),
            PatchProposal(
                root_cause="c",
                files={"app/modules/estoque/service.py": "ok"},
                learned_invariant="i",
            ),
        ]
    )
    monkeypatch.setattr(orchestrator, "_ask_llm", lambda prompt, schema: next(answers))
    agent = AgentScopeConfig(
        name="estoque-guardian",
        owner_paths=["app/modules/estoque/**"],
        test_commands=TestCommandsConfig(unit="pytest"),
    )
    event = ErrorEvent(
        event_id="abcdef123456",
        fingerprint="fp",
        exception_type="ZeroDivisionError",
        exception_message="division by zero",
        culprit_file="app/modules/estoque/service.py",
        culprit_function="cobertura",
        frames=[],
    )
    outcome = orchestrator.heal(event, SandboxConfig(), ScopeContextBundle(agent, "", {}, {}, ""))

    assert outcome.repro_test_path == "tests/regressions/test_cobertura_abcdef12.py"
    assert "tests/regressions/test_cobertura.py" not in runner.patches[0]
