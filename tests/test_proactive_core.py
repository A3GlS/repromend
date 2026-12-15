# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Núcleo do modo proativo: só vira achado o que falha no PR e passava antes dele."""

from pathlib import Path
from typing import Any

from repromend.daemon.proactive import auditor
from repromend.daemon.proactive.edge_case_gen import EdgeCaseProber, parse_outcomes
from repromend.daemon.proactive.pr_analyzer import (
    EdgeTestCandidate,
    ProactiveProposal,
    build_prompt,
)
from repromend.schemas.config import (
    AgentScopeConfig,
    SandboxConfig,
    TestCommandsConfig,
)
from repromend.schemas.events import CommandExecution, SandboxResult
from repromend.schemas.proactive import ChangedFile, PRChangeSet, ProactiveConfig

FILE = "app/modules/estoque/service.py"
P1 = "tests/regressions/test_proactive_01.py"
P2 = "tests/regressions/test_proactive_02.py"
P3 = "tests/regressions/test_proactive_03.py"


def _agent(enabled: bool = True) -> AgentScopeConfig:
    return AgentScopeConfig(
        name="estoque-guardian",
        owner_paths=["app/modules/estoque/**"],
        test_commands=TestCommandsConfig(unit="pytest", repro_dir="tests/regressions"),
        proactive=ProactiveConfig(enabled=enabled, max_edge_tests_per_pr=3),
    )


def _sandbox() -> SandboxConfig:
    return SandboxConfig(base_image="img:test")


def _candidate(code: str, file: str = FILE, title: str = "t") -> EdgeTestCandidate:
    return EdgeTestCandidate(kind="edge_case", title=title, file=file, test_code=code)


def _changeset(status: str = "modified", path: str = FILE) -> PRChangeSet:
    return PRChangeSet(
        agent_name="estoque-guardian",
        base_sha="aaa111",
        head_sha="bbb222",
        title="baixa de saldo",
        files=[
            ChangedFile(path=path, status=status, patch="+    item.saldo -= qtd", changed_lines=[3])
        ],  # type: ignore[arg-type]
    )


class _Runner:
    """Sandbox de mentira: devolve a saída do pytest combinada para cada commit."""

    def __init__(self, outputs: dict[str, str]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[str, list[str], Any]] = []

    def run_validation(
        self,
        sandbox_cfg: Any,
        agent_cfg: Any,
        commit_sha: str = "HEAD",
        patches: dict[str, str] | None = None,
        extra_test_command: str | None = None,
    ) -> SandboxResult:
        self.calls.append((commit_sha, sorted(patches or {}), agent_cfg))
        out = self.outputs[commit_sha]
        return SandboxResult(
            run_id="r",
            success="FAILED" not in out,
            failed_stage=None if "FAILED" not in out else "unit",
            executions=[
                CommandExecution(
                    command="pytest", exit_code=1, stdout=out, stderr="", duration_seconds=0.1
                )
            ],
        )


# --- Leitura do resumo do pytest ---


def test_parse_outcomes_separates_bug_from_broken_test() -> None:
    output = "\n".join(
        [
            f"PASSED {P1}::test_ok",
            f"FAILED {P2}::test_saldo - AssertionError: assert -3 >= 0",
            f"FAILED {P3}::test_x - NameError: name 'baixar' is not defined",
            "ERROR tests/regressions/test_proactive_04.py - ModuleNotFoundError: x",
        ]
    )
    paths = [
        P1,
        P2,
        P3,
        "tests/regressions/test_proactive_04.py",
        "tests/regressions/test_proactive_05.py",
    ]

    assert parse_outcomes(output, paths) == {
        P1: "passed",
        P2: "failed",
        P3: "broken",
        "tests/regressions/test_proactive_04.py": "broken",
        "tests/regressions/test_proactive_05.py": "missing",
    }


def test_wrong_call_signature_is_a_broken_test() -> None:
    output = (
        f"FAILED {P1}::test_a - TypeError: baixar() missing 1 required positional argument: 'qtd'"
    )
    assert parse_outcomes(output, [P1]) == {P1: "broken"}


# --- Prova na sandbox: falha no PR, passava antes ---

GOOD = "def test_a():\n    assert baixar(1) >= 0\n"


def test_only_regressions_become_findings() -> None:
    runner = _Runner(
        {
            "bbb222": "\n".join(
                [
                    f"FAILED {P1}::test_a - AssertionError: assert -3 >= 0",
                    f"FAILED {P2}::test_b - AssertionError: assert 1 == 2",
                    f"PASSED {P3}::test_c",
                ]
            ),
            "aaa111": "\n".join([f"PASSED {P1}::test_a", f"FAILED {P2}::test_b - AssertionError"]),
        }
    )
    candidates = [_candidate(GOOD, title="saldo"), _candidate(GOOD), _candidate(GOOD)]

    result = EdgeCaseProber(runner).probe(  # type: ignore[arg-type]
        candidates, _agent(), _sandbox(), base_sha="aaa111", head_sha="bbb222", added_files=set()
    )

    assert [f.title for f in result.findings] == ["saldo"]
    assert result.findings[0].test_path == P1
    assert "assert -3 >= 0" in result.findings[0].evidence
    assert result.pre_existing == 1  # P2 também falhava antes: expectativa suspeita
    assert result.tried == 3 and result.discarded == 0
    # Na base, só roda o que falhou no PR.
    assert [(sha, paths) for sha, paths, _ in runner.calls] == [
        ("bbb222", [P1, P2, P3]),
        ("aaa111", [P1, P2]),
    ]


def test_probe_skips_project_lint_and_suite() -> None:
    runner = _Runner({"bbb222": f"PASSED {P1}::test_a"})
    agent = _agent().model_copy(update={"lint_command": "ruff check ."})

    EdgeCaseProber(runner).probe(  # type: ignore[arg-type]
        [_candidate(GOOD)],
        agent,
        _sandbox(),
        base_sha="aaa111",
        head_sha="bbb222",
        added_files=set(),
    )

    probe_agent = runner.calls[0][2]
    assert probe_agent.lint_command is None
    assert probe_agent.test_commands.contract is None
    assert probe_agent.test_commands.unit.startswith("pytest -rA")


def test_tests_without_assertion_never_run() -> None:
    runner = _Runner({})
    result = EdgeCaseProber(runner).probe(  # type: ignore[arg-type]
        [_candidate("def test_a():\n    baixar(1)\n")],
        _agent(),
        _sandbox(),
        base_sha="aaa111",
        head_sha="bbb222",
        added_files=set(),
    )
    assert runner.calls == [] and result.discarded == 1 and not result.findings


def test_new_file_failing_counts_without_base() -> None:
    runner = _Runner(
        {
            "bbb222": f"FAILED {P1}::test_a - AssertionError: assert None == 0",
            "aaa111": f"ERROR {P1} - ModuleNotFoundError: No module named 'novo'",
        }
    )
    novo = "app/modules/estoque/novo.py"
    result = EdgeCaseProber(runner).probe(  # type: ignore[arg-type]
        [_candidate(GOOD, file=novo)],
        _agent(),
        _sandbox(),
        base_sha="aaa111",
        head_sha="bbb222",
        added_files={novo},
    )
    assert len(result.findings) == 1


# --- Auditoria inteira ---


class _Orchestrator:
    def __init__(self, proposal: ProactiveProposal) -> None:
        self.proposal = proposal
        self.prompts: list[str] = []
        self.exchanges: list[str] = []

    def start_exchange(self, exchange_id: str) -> str:
        self.exchanges.append(exchange_id)
        return "N0NCE"

    def ask(self, prompt: str, schema: Any) -> ProactiveProposal:
        self.prompts.append(prompt)
        return self.proposal


def _audit(
    tmp_path: Path,
    changeset: PRChangeSet,
    orchestrator: Any,
    runner: Any,
    agent: AgentScopeConfig | None = None,
) -> Any:
    return auditor.audit_changeset(
        changeset,
        agent or _agent(),
        _sandbox(),
        repo_path=tmp_path,
        state_dir=tmp_path,
        model="manual/teste",
        runner=runner,
        orchestrator=orchestrator,
    )


def test_audit_reports_proven_bug(tmp_path: Path) -> None:
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "estoque-guardian.md").write_text("- Saldo nunca fica negativo.")
    fora = _candidate(GOOD, file="app/modules/pedidos/x.py")
    orchestrator = _Orchestrator(
        ProactiveProposal(candidates=[_candidate(GOOD, title="saldo"), fora])
    )
    runner = _Runner(
        {
            "bbb222": f"FAILED {P1}::test_a - AssertionError: assert -3 >= 0",
            "aaa111": f"PASSED {P1}::test_a",
        }
    )

    report = _audit(tmp_path, _changeset(), orchestrator, runner)

    assert report.status == "findings"
    assert [f.title for f in report.findings] == ["saldo"]
    assert report.tests_tried == 1  # o teste de arquivo fora do PR nem roda
    prompt = orchestrator.prompts[0]
    assert "Saldo nunca fica negativo." in prompt
    assert "item.saldo -= qtd" in prompt
    assert "N0NCE" in prompt  # diff e memória entram como dado externo marcado
    assert orchestrator.exchanges == ["proactive-bbb222-estoque-guardian"]


def test_audit_skips_when_disabled_or_no_python(tmp_path: Path) -> None:
    orchestrator = _Orchestrator(ProactiveProposal())
    assert (
        _audit(tmp_path, _changeset(), orchestrator, None, _agent(enabled=False)).status
        == "skipped"
    )
    docs = _changeset(path="app/modules/estoque/README.md")
    assert _audit(tmp_path, docs, orchestrator, None).status == "skipped"
    assert orchestrator.prompts == []


def test_audit_refuses_revisions_that_look_like_options(tmp_path: Path) -> None:
    changeset = _changeset().model_copy(update={"head_sha": "--output=/tmp/x"})
    report = _audit(tmp_path, changeset, _Orchestrator(ProactiveProposal()), None)
    assert report.status == "error"


def test_audit_is_clean_when_model_sees_no_risk(tmp_path: Path) -> None:
    report = _audit(tmp_path, _changeset(), _Orchestrator(ProactiveProposal()), _Runner({}))
    assert report.status == "clean" and report.findings == []


def test_prompt_caps_test_count_and_marks_diff_as_external() -> None:
    prompt = build_prompt(_changeset(), _agent(), {FILE: "def baixar(): ..."}, "", "N0NCE", 3)
    assert "até 3 testes" in prompt
    assert prompt.count("N0NCE") >= 3


# Saída real do pytest (Windows usa "\" nos frames; o resumo cortaria a mensagem).
REAL_OUTPUT = """\
================================== FAILURES ===================================
___________________________________ test_d ____________________________________
tests\\regressions\\test_proactive_01.py:2: in test_d
    baixar(1)
E   NameError: name 'baixar' is not defined
___________________________________ test_f ____________________________________
tests\\regressions\\test_proactive_02.py:3: in test_f
    assert calcula() == 1
app.py:2: in calcula
    return naoexiste + 1
E   NameError: name 'naoexiste' is not defined
=========================== short test summary info ===========================
FAILED tests/regressions/test_proactive_01.py::test_d - NameError: name 'baix...
FAILED tests/regressions/test_proactive_02.py::test_f - NameError: name 'naoe...
"""


def test_error_raised_inside_the_app_is_a_bug_not_a_broken_test() -> None:
    assert parse_outcomes(REAL_OUTPUT, [P1, P2]) == {P1: "broken", P2: "failed"}
