# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Daemon em container: o clone da sandbox precisa estar num caminho que o Docker do host vê."""

import tempfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from repromend.daemon.sandbox.runner import WORK_DIR_ENV, SandboxRunner, new_workspace

ROOT = Path(__file__).resolve().parents[1]


def test_workspace_goes_to_configured_work_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "work"  # ainda não existe: o runner cria
    monkeypatch.setenv(WORK_DIR_ENV, str(work))
    workspace = new_workspace("abc123")
    assert workspace.parent == work
    assert workspace.name.startswith("repromend-abc123-")
    assert workspace.is_dir()


def test_workspace_defaults_to_system_temp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WORK_DIR_ENV, raising=False)
    workspace = new_workspace("def456")
    try:
        assert workspace.parent == Path(tempfile.gettempdir())
    finally:
        workspace.rmdir()


class _Container:
    def __init__(self, exit_code: int) -> None:
        self.exit_code = exit_code
        self.commands: list[Any] = []

    def exec_run(self, cmd: Any) -> tuple[int, bytes]:
        self.commands.append(cmd)
        return self.exit_code, b""


def test_empty_workspace_in_sandbox_fails_with_the_cause() -> None:
    runner = SandboxRunner.__new__(SandboxRunner)
    with pytest.raises(RuntimeError, match=WORK_DIR_ENV):
        runner._check_workspace_visible(_Container(1), Path("/tmp/x"))  # type: ignore[arg-type]

    ok = _Container(0)
    runner._check_workspace_visible(ok, Path("/tmp/x"))  # type: ignore[arg-type]
    assert ok.commands == [["test", "-d", "/workspace/.git"]]


def test_compose_mounts_work_dir_at_same_path_and_passes_gemini_key() -> None:
    compose = yaml.safe_load(
        (ROOT / "examples" / "erp" / "docker-compose.override.yml").read_text(encoding="utf-8")
    )
    daemon = compose["services"]["repromend-daemon"]
    env = dict(item.split("=", 1) for item in daemon["environment"])
    work_dir = env[WORK_DIR_ENV]
    assert f"{work_dir}:{work_dir}" in daemon["volumes"]
    assert env["GEMINI_API_KEY"] == "${GEMINI_API_KEY:-}"


def test_daemon_image_trusts_mounted_repository() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "safe.directory" in dockerfile
