# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

from pathlib import Path

from repromend.sdk.middleware import ReproMendMiddleware
from repromend.sdk.sanitizer import EXTERNAL_PREFIX, is_app_frame, normalize_path


def test_app_files_become_relative(tmp_path: Path) -> None:
    source = tmp_path / "app" / "inventory" / "service.py"
    assert normalize_path(str(source), tmp_path) == "app/inventory/service.py"


def test_libraries_lose_the_machine_path(tmp_path: Path) -> None:
    lib = "C:/Users/fulano/proj/.venv/Lib/site-packages/starlette/routing.py"
    assert normalize_path(lib, tmp_path) == f"{EXTERNAL_PREFIX}starlette/routing.py"
    stdlib = "/usr/lib/python3.12/asyncio/runners.py"
    assert normalize_path(stdlib, tmp_path) == f"{EXTERNAL_PREFIX}runners.py"


def test_venv_inside_the_app_is_external(tmp_path: Path) -> None:
    inside = tmp_path / ".venv" / "Lib" / "site-packages" / "fastapi" / "routing.py"
    assert normalize_path(str(inside), tmp_path) == f"{EXTERNAL_PREFIX}fastapi/routing.py"


def test_is_app_frame() -> None:
    assert is_app_frame("app/inventory/service.py")
    assert not is_app_frame(f"{EXTERNAL_PREFIX}starlette/routing.py")
    assert not is_app_frame("unknown")


def test_culprit_is_last_app_frame_and_no_absolute_paths(tmp_path: Path) -> None:
    app_file = tmp_path / "app" / "service.py"
    app_file.parent.mkdir()
    app_file.write_text(
        "import json\n\ndef parse(raw):\n    return json.loads(raw)\n", encoding="utf-8"
    )
    namespace: dict[str, object] = {}
    exec(compile(app_file.read_text(encoding="utf-8"), str(app_file), "exec"), namespace)

    async def app(scope: object, receive: object, send: object) -> None:
        return None

    middleware = ReproMendMiddleware(app, app_root=tmp_path, enabled=True)
    try:
        namespace["parse"]("{")  # type: ignore[operator]
    except ValueError as exc:
        event = middleware._build_event(exc, {"type": "http", "headers": []}, b"")

    assert event.culprit_file == "app/service.py"
    assert event.culprit_function == "parse"
    for frame in event.frames:
        assert not Path(frame.filename).is_absolute(), frame.filename
        assert ":" not in frame.filename.split("/")[0], frame.filename
