# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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
    "senha",
    "credential",
    "session",
    "private_key",
    "access_key",
}


def _normalize_key(key: object) -> str:
    """Compara chaves sem diferenciar maiúsculas, hífen, ponto ou espaço.

    Cabeçalhos usam hífen ("X-API-Key", "api-key") e a lista usa sublinhado ("api_key"):
    sem isso, a chave de API passava sem redação.
    """
    return str(key).lower().replace("-", "_").replace(".", "_").replace(" ", "_")


def redact_value(data: Any, extra_keys: set[str] | None = None) -> Any:
    sensitive = {_normalize_key(k) for k in DEFAULT_SENSITIVE_KEYS | set(extra_keys or set())}

    if isinstance(data, dict):
        cleaned: dict[str, Any] = {}
        for key, value in data.items():
            key_lower = _normalize_key(key)
            if any(s in key_lower for s in sensitive):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = redact_value(value, extra_keys)
        return cleaned

    if isinstance(data, list):
        return [redact_value(item, extra_keys) for item in data]

    return data


# Quadros de fora da aplicação (bibliotecas, stdlib) vão sem o caminho absoluto da máquina:
# só "<external>/" mais o trecho depois de site-packages, ou o nome do arquivo.
EXTERNAL_PREFIX = "<external>/"


def normalize_path(filename: str, app_root: Path) -> str:
    path = Path(filename)
    try:
        relative = path.resolve().relative_to(app_root.resolve()).as_posix()
    except (ValueError, OSError):
        relative = None
    if relative is not None and "site-packages" not in Path(relative).parts:
        return relative
    parts = path.as_posix().split("/")
    if "site-packages" in parts:
        tail = parts[len(parts) - parts[::-1].index("site-packages") :]
        return EXTERNAL_PREFIX + "/".join(tail)
    return EXTERNAL_PREFIX + path.name


# Chaves de API costumam ir na query string ("?api_key=..."): URLs saem sem query,
# fragmento e usuário/senha.
_URL_EXTRAS = re.compile(
    r"(https?://)(?:[^\s'\"<>/@]+@)?([^\s'\"<>?#]+)(?:[?#](?:[^\s'\"<>]*[^\s'\"<>.,;:!)\]])?)?"
)


def strip_url_secrets(text: str) -> str:
    """Tira query string, fragmento e usuário/senha das URLs citadas num texto."""
    return _URL_EXTRAS.sub(r"\1\2", text)


# Dados pessoais que aparecem em mensagens de erro ("cliente joao@x.com não encontrado",
# "CPF 123.456.789-09 inválido"). A ordem importa: CNPJ antes de CPF, cartão antes de
# telefone. O IP vem depois de URL/e-mail para não cortar hosts.
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_CNPJ = re.compile(r"(?<![\d.])\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?![\d.])")
_CPF = re.compile(r"(?<![\d.])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d.])")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE = re.compile(
    r"(?<!\d)(?:\+?55[\s-]?)?\(?\d{2}\)?[\s-]?9?\d{4}[\s-]\d{4}(?!\d)"
    r"|\+\d{1,3}[\s-]?\(?\d{2,3}\)?[\s-]?\d{4,5}[\s-]?\d{4}(?!\d)"
)
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _mask_card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return "[cartão]" if 13 <= len(digits) <= 19 and _luhn_ok(digits) else match.group(0)


def mask_personal_data(text: str) -> str:
    """Troca e-mail, CPF, CNPJ, cartão, telefone e IP por marcadores ([email], [cpf]...)."""
    text = _EMAIL.sub("[email]", text)
    text = _CNPJ.sub("[cnpj]", text)
    text = _CARD.sub(_mask_card, text)
    text = _CPF.sub("[cpf]", text)
    text = _PHONE.sub("[telefone]", text)
    return _IPV4.sub("[ip]", text)


def clean_url(value: object) -> str | None:
    """`esquema://host[:porta]/caminho`, sem query, fragmento nem credenciais."""
    try:
        parts = urlsplit(str(value))
        port = parts.port
    except ValueError:
        return None
    if not parts.scheme or not parts.hostname:
        return None
    netloc = parts.hostname + (f":{port}" if port else "")
    return f"{parts.scheme}://{netloc}{parts.path}"


def is_app_frame(filename: str) -> bool:
    """Quadro do código da própria aplicação (candidato a arquivo culpado)."""
    return not filename.startswith(EXTERNAL_PREFIX) and filename != "unknown"


def build_fingerprint(exception_type: str, culprit_file: str, culprit_function: str) -> str:
    raw = f"{exception_type}:{culprit_file}:{culprit_function}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
