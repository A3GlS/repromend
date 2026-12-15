# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""A versão sai de um lugar só; o que não dá para derivar dela é conferido aqui."""

from pathlib import Path

from repromend import __version__
from repromend.daemon import api

ROOT = Path(__file__).parents[1]
SHORT = ".".join(__version__.split(".")[:2])


def test_api_reports_the_package_version() -> None:
    assert api.health()["version"] == api.app.version == __version__


def test_panel_and_docs_show_the_current_version() -> None:
    panel = (ROOT / "src/repromend/daemon/ui/index.html").read_text(encoding="utf-8")
    assert f'<span class="brand-version">v{SHORT}</span>' in panel
    for readme in ("README.md", "README.pt-BR.md"):
        assert f"## Status — v{__version__}," in (ROOT / readme).read_text(encoding="utf-8")
