# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

from pathlib import Path

from repromend.daemon.scope.ast_mapper import build_scope_context, extract_public_signatures
from repromend.schemas.config import AgentScopeConfig, TestCommandsConfig


def test_extract_public_signatures_strips_function_bodies(tmp_path: Path) -> None:
    sample = tmp_path / "contracts.py"
    sample.write_text(
        "from decimal import Decimal\n\n"
        "class PedidoSchema:\n"
        "    def calcular_total(self, qtd: int, preco: Decimal) -> Decimal:\n"
        "        segredo_interno = qtd * preco\n"
        "        return segredo_interno\n",
        encoding="utf-8",
    )

    sigs = extract_public_signatures(sample)
    assert "from decimal import Decimal" in sigs
    assert "class PedidoSchema:" in sigs
    assert "def calcular_total(self, qtd: int, preco: Decimal) -> Decimal: ..." in sigs
    assert "segredo_interno" not in sigs


def test_build_scope_context_reads_memory_and_scope(tmp_path: Path) -> None:
    mod_dir = tmp_path / "app" / "modules" / "estoque"
    mod_dir.mkdir(parents=True)
    (mod_dir / "service.py").write_text("def baixar():\n    return 1\n", encoding="utf-8")

    state_dir = tmp_path / "state"
    mem_dir = state_dir / "memory"
    mem_dir.mkdir(parents=True)
    (mem_dir / "estoque-guardian.md").write_text("- Nunca permitir saldo < 0\n", encoding="utf-8")

    agent = AgentScopeConfig(
        name="estoque-guardian",
        owner_paths=["app/modules/estoque/**"],
        test_commands=TestCommandsConfig(unit="pytest tests/estoque"),
    )

    bundle = build_scope_context(
        tmp_path, agent, "app/modules/estoque/service.py", state_dir
    )
    assert "app/modules/estoque/service.py" in bundle.scope_files
    assert "Nunca permitir saldo < 0" in bundle.module_memory
    assert not (tmp_path / ".repromend").exists()


def test_culprit_file_always_in_scope_and_first(tmp_path: Path) -> None:
    mod_dir = tmp_path / "app" / "modules" / "estoque"
    mod_dir.mkdir(parents=True)
    for name in ["a.py", "b.py", "c.py", "zz_turnover.py"]:
        (mod_dir / name).write_text(f"# {name}\n", encoding="utf-8")
    agent = AgentScopeConfig(
        name="estoque-guardian",
        owner_paths=["app/modules/estoque/**"],
        test_commands=TestCommandsConfig(unit="pytest"),
    )

    bundle = build_scope_context(
        tmp_path, agent, "./app/modules/estoque/zz_turnover.py", tmp_path, max_scope_files=2
    )

    assert list(bundle.scope_files) == [
        "app/modules/estoque/zz_turnover.py",
        "app/modules/estoque/a.py",
    ]


def test_module_files_are_found_in_subfolders(tmp_path: Path) -> None:
    # Path.glob("**") só devolve pastas antes do Python 3.13: o escopo ficava vazio.
    mod_dir = tmp_path / "app" / "modules" / "estoque"
    (mod_dir / "sub").mkdir(parents=True)
    (mod_dir / "a.py").write_text("# a\n", encoding="utf-8")
    (mod_dir / "sub" / "b.py").write_text("# b\n", encoding="utf-8")
    (mod_dir / "notes.txt").write_text("x\n", encoding="utf-8")
    (tmp_path / "app" / "other.py").write_text("# fora\n", encoding="utf-8")
    agent = AgentScopeConfig(
        name="estoque-guardian",
        owner_paths=["app/modules/estoque/**"],
        test_commands=TestCommandsConfig(unit="pytest"),
    )

    bundle = build_scope_context(tmp_path, agent, "app/modules/estoque/a.py", tmp_path)

    assert sorted(bundle.scope_files) == [
        "app/modules/estoque/a.py",
        "app/modules/estoque/sub/b.py",
    ]
