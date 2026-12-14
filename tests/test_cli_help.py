from typer.testing import CliRunner

from repromend.daemon import cli


def test_init_has_a_description_in_help() -> None:
    result = CliRunner().invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    init_line = next(line for line in result.output.splitlines() if " init " in line)
    assert "Gera um arquivo agent-scope.yaml inicial" in init_line
    assert cli.init.__doc__ and cli.init.__doc__.startswith("Gera um arquivo")
