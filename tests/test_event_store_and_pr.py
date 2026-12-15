# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

from pathlib import Path

import pytest

from repromend.daemon.orchestrator.loop import HealingOutcome
from repromend.daemon.storage import EventStore, load_event_file
from repromend.daemon.vcs.github_pr import GitHubPRCreator, build_branch_name, build_pr_description
from repromend.schemas.events import ErrorEvent, StackFrame


def _sample_event() -> ErrorEvent:
    return ErrorEvent(
        event_id="evt123456789",
        fingerprint="abcdef1234567890",
        exception_type="ValueError",
        exception_message="Saldo insuficiente",
        culprit_file="app/modules/estoque/service.py",
        culprit_function="baixar_saldo",
        frames=[
            StackFrame(
                filename="app/modules/estoque/service.py",
                lineno=42,
                function="baixar_saldo",
                code_line="raise ValueError('Saldo insuficiente')",
            )
        ],
    )


def test_event_store_roundtrip_and_outcome_listing(tmp_path: Path) -> None:
    store = EventStore(tmp_path / ".repromend")
    event = _sample_event()
    saved_path = store.save_event(event)

    loaded_by_path = load_event_file(saved_path)
    loaded_by_id = store.load_event(event.event_id)
    assert loaded_by_path.event_id == event.event_id
    assert loaded_by_id.fingerprint == event.fingerprint

    outcome = HealingOutcome(
        status="fixed",
        iterations_used=1,
        repro_test_path="tests/estoque/regressions/test_repro.py",
        patches={"app/modules/estoque/service.py": "# fixed"},
        root_cause="Faltava validar saldo antes do débito",
        learned_invariant="Nunca debitar estoque quando saldo < quantidade",
    )
    store.save_outcome(event.event_id, "estoque-guardian", outcome)

    recent = store.list_recent_outcomes()
    assert len(recent) == 1
    assert recent[0]["agent_name"] == "estoque-guardian"
    assert recent[0]["outcome"]["status"] == "fixed"


def test_github_pr_creator_saves_local_draft_in_dry_run(tmp_path: Path) -> None:
    event = _sample_event()
    outcome = HealingOutcome(
        status="fixed",
        iterations_used=2,
        repro_test_path="tests/estoque/regressions/test_repro_saldo.py",
        patches={
            "tests/estoque/regressions/test_repro_saldo.py": "def test_repro(): assert True",
            "app/modules/estoque/service.py": "def baixar_saldo(): return True",
        },
        root_cause="Saldo negativo não validado",
        learned_invariant="Validar saldo >= quantidade antes de debitar",
    )

    branch = build_branch_name("estoque-guardian", event)
    assert branch == "repromend/estoque-guardian/abcdef12-evt123"

    desc = build_pr_description("estoque-guardian", event, outcome)
    assert "Saldo negativo não validado" in desc
    assert "Validar saldo >= quantidade antes de debitar" in desc

    creator = GitHubPRCreator(dry_run=True, drafts_dir=tmp_path / "drafts")
    result = creator.create_fix_pr("estoque-guardian", event, outcome)

    assert result.created is False
    assert result.dry_run is True
    assert result.draft_path is not None
    draft_content = Path(result.draft_path).read_text(encoding="utf-8")
    assert "fix(estoque-guardian): resolve ValueError in baixar_saldo" in draft_content
    assert "app/modules/estoque/service.py" in draft_content


def test_validation_note_reflects_the_sandbox() -> None:
    from repromend.daemon.vcs.github_pr import build_validation_note
    from repromend.schemas.config import (
        AgentScopeConfig,
        PostgresServiceConfig,
        SandboxConfig,
        TestCommandsConfig,
    )

    agent = AgentScopeConfig(
        name="inventory-guardian",
        owner_paths=["app/inventory/**"],
        lint_command="ruff check .",
        test_commands=TestCommandsConfig(unit="pytest tests/unit", contract="pytest tests/c"),
    )
    no_db = build_validation_note(agent, SandboxConfig())
    assert "sem acesso à rede, sem banco de dados" in no_db
    assert "Postgres" not in no_db
    assert no_db.endswith("lint, teste de reprodução, testes unitários e testes de contrato.")

    minimal = AgentScopeConfig(
        name="x", owner_paths=["app/**"], test_commands=TestCommandsConfig(unit="pytest")
    )
    with_db = build_validation_note(minimal, SandboxConfig(postgres=PostgresServiceConfig()))
    assert "PostgreSQL efêmero" in with_db
    assert with_db.endswith("teste de reprodução e testes unitários.")


@pytest.mark.parametrize(
    "bad_id", ["../outcomes/x", "..\\..\\settings", "/etc/passwd", "C:\\Windows\\win", "", "a" * 65]
)
def test_event_id_never_leaves_its_folder(tmp_path: Path, bad_id: str) -> None:
    store = EventStore(tmp_path / "state")
    (tmp_path / "settings.json").write_text("{}", encoding="utf-8")

    assert store.has_event(bad_id) is False
    assert store.read_progress(bad_id) == []
    assert store.incident_detail(bad_id) is None
    assert store.is_running(bad_id) is False
    store.append_progress(bad_id, "received", {})
    assert not any((tmp_path / "state" / "progress").iterdir())
    with pytest.raises(ValueError):
        store.load_event(bad_id)
    with pytest.raises(ValueError):
        store.start_replay(bad_id)
