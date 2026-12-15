# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

from pathlib import Path

from repromend.daemon.cooldown import CooldownStore


def test_cooldown_deduplicates_within_window(tmp_path: Path) -> None:
    store = CooldownStore(tmp_path / "state.db")

    assert store.should_process("fp-1", "estoque-guardian", cooldown_minutes=20) is True
    assert store.should_process("fp-1", "estoque-guardian", cooldown_minutes=20) is False
    assert store.should_process("fp-2", "estoque-guardian", cooldown_minutes=20) is True
