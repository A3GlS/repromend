# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Travas que valem para a suíte inteira."""

import litellm
import pytest


@pytest.fixture(autouse=True)
def _no_real_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    # Um teste que chegue ao modelo de verdade faria chamada paga pela rede quando houver
    # chave no ambiente. Quem precisa do modelo troca `completion` por um dublê.
    def _blocked(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Teste tentou chamar o modelo de verdade; use um dublê.")

    monkeypatch.setattr(litellm, "completion", _blocked)
