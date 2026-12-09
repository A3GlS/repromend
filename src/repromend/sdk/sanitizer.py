# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

import hashlib
from pathlib import Path
from typing import Any

DEFAULT_SENSITIVE_KEYS = {
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "cpf",
    "cnpj",
    "credit_card",
    "cvv",
}


def redact_value(data: Any, extra_keys: set[str] | None = None) -> Any:
    sensitive = DEFAULT_SENSITIVE_KEYS | {k.lower() for k in (extra_keys or set())}

    if isinstance(data, dict):
        cleaned: dict[str, Any] = {}
        for key, value in data.items():
            key_lower = str(key).lower()
            if any(s in key_lower for s in sensitive):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = redact_value(value, extra_keys)
        return cleaned

    if isinstance(data, list):
        return [redact_value(item, extra_keys) for item in data]

    return data


def normalize_path(filename: str, app_root: Path) -> str:
    try:
        return Path(filename).resolve().relative_to(app_root.resolve()).as_posix()
    except ValueError:
        return Path(filename).as_posix()


def build_fingerprint(exception_type: str, culprit_file: str, culprit_function: str) -> str:
    raw = f"{exception_type}:{culprit_file}:{culprit_function}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
