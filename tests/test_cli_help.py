# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

import re

from typer.testing import CliRunner

from repromend.daemon import cli

# No GitHub Actions o typer força cor na ajuda; tira os códigos ANSI antes de ler o texto.
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def test_init_has_a_description_in_help() -> None:
    result = CliRunner().invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    lines = ANSI.sub("", result.output).splitlines()
    init_line = next(line for line in lines if " init " in line)
    assert "Gera um arquivo agent-scope.yaml inicial" in init_line
    assert cli.init.__doc__ and cli.init.__doc__.startswith("Gera um arquivo")
