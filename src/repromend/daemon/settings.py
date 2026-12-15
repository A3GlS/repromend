# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Configurações de conexão que o painel pode mudar: modelo, GitHub e alertas.

Ordem de precedência de cada valor: o que foi salvo pelo painel, depois a variável de
ambiente, depois o padrão. O arquivo fica na pasta de estado do daemon (`settings.json`,
fora do repositório alvo e do Git) e, no Linux/macOS, só o dono do processo lê.

As chaves nunca saem do daemon: a API do painel devolve só "configurada" e os 4 últimos
caracteres. Nada aqui escreve em `os.environ`: quem precisa de um valor pede a este módulo.
"""

import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from repromend.schemas.config import DEFAULT_LLM_MODEL

Source = Literal["painel", "ambiente", "padrão"]

_URL = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_REPO = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
# Formato do LiteLLM: provedor/modelo (ex.: gemini/gemini-3.5-flash).
# Sem o provedor, a chamada falha.
# provedor/modelo, conferido em duas partes de tamanho fixo: sem `*` seguido de outro
# trecho que aceite os mesmos caracteres, a checagem é linear em qualquer texto.
_MODEL_PROVIDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,49}")
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,149}")
MAX_SECRET_CHARS = 500


@dataclass(frozen=True)
class Field:
    name: str
    env: str | None
    label: str
    group: Literal["llm", "github", "alerts", "app"]
    secret: bool = False
    default: str | None = None
    kind: Literal["text", "url", "bool", "choice", "repo", "ref", "model"] = "text"
    choices: tuple[str, ...] = ()


FIELDS: tuple[Field, ...] = (
    Field("llm_model", "LLM_MODEL", "Modelo", "llm", default=DEFAULT_LLM_MODEL, kind="model"),
    Field("llm_api_key", None, "Chave da API do modelo", "llm", secret=True),
    Field("llm_api_base", "LLM_API_BASE", "Servidor do modelo (opcional)", "llm", kind="url"),
    Field("github_token", "GITHUB_TOKEN", "Token do GitHub", "github", secret=True),
    Field("github_repo", "GITHUB_REPO", "Repositório (dono/nome)", "github", kind="repo"),
    Field(
        "github_base_branch",
        "GITHUB_BASE_BRANCH",
        "Branch base",
        "github",
        default="main",
        kind="ref",
    ),
    Field(
        "pr_dry_run",
        "REPROMEND_PR_DRY_RUN",
        "Só rascunho (não abrir PR)",
        "github",
        default="false",
        kind="bool",
    ),
    Field(
        "alert_webhook_url",
        "REPROMEND_ALERT_WEBHOOK_URL",
        "URL do webhook",
        "alerts",
        secret=True,
        kind="url",
    ),
    Field("alert_token", "REPROMEND_ALERT_TOKEN", "Token do webhook", "alerts", secret=True),
    Field(
        "alert_detail",
        "REPROMEND_ALERT_DETAIL",
        "Detalhe no alerta",
        "alerts",
        default="masked",
        kind="choice",
        choices=("masked", "minimal", "full"),
    ),
    Field("public_url", "REPROMEND_PUBLIC_URL", "Endereço público do painel", "app", kind="url"),
)
FIELD_BY_NAME = {field.name: field for field in FIELDS}
FIELD_BY_ENV = {field.env: field for field in FIELDS if field.env}

# A chave do modelo também é lida da variável do provedor, como faz o LiteLLM.
_PROVIDER_KEY_ENV = {
    "anthropic/": "ANTHROPIC_API_KEY",
    "openai/": "OPENAI_API_KEY",
    "gemini/": "GEMINI_API_KEY",
}


def provider_key_env(model: str) -> str | None:
    for prefix, env in _PROVIDER_KEY_ENV.items():
        if model.startswith(prefix):
            return env
    return None


def mask(value: str) -> str:
    return f"…{value[-4:]}" if len(value) > 8 else "…"


def _is_model_name(value: str) -> bool:
    provider, slash, name = value.partition("/")
    return bool(slash and _MODEL_PROVIDER.fullmatch(provider) and _MODEL_NAME.fullmatch(name))


def _validate(field: Field, value: str) -> str:
    value = value.strip()
    if field.secret:
        if len(value) > MAX_SECRET_CHARS or any(c in value for c in "\r\n\t"):
            raise ValueError(f"{field.label}: valor inválido")
    if field.kind == "url" and not _URL.fullmatch(value):
        raise ValueError(f"{field.label}: use uma URL http(s)")
    if field.kind == "repo" and not _REPO.fullmatch(value):
        raise ValueError(f"{field.label}: use o formato dono/nome")
    if field.kind == "ref" and (not _REF.fullmatch(value) or ".." in value):
        raise ValueError(f"{field.label}: nome de branch inválido")
    if field.kind == "model" and not _is_model_name(value):
        raise ValueError(
            f"{field.label}: use provedor/modelo, por exemplo gemini/gemini-3.5-flash "
            "ou anthropic/claude-sonnet-5-5"
        )
    if field.kind == "bool":
        if value.lower() not in ("true", "false"):
            raise ValueError(f"{field.label}: use true ou false")
        value = value.lower()
    if field.kind == "choice" and value not in field.choices:
        raise ValueError(f"{field.label}: use {', '.join(field.choices)}")
    return value


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._saved = self._read()

    def _read(self) -> dict[str, str]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if k in FIELD_BY_NAME and isinstance(v, str) and v}

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        # 0600 desde a criação: a chave nunca fica legível por outro usuário da máquina.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.path)

    def resolve(self, name: str) -> tuple[str | None, Source | None]:
        field = FIELD_BY_NAME[name]
        saved = self._saved.get(name)
        if saved:
            return saved, "painel"
        env_name = field.env
        if name == "llm_api_key":
            env_name = provider_key_env(self.get("llm_model") or "")
        env_value = (os.getenv(env_name) or "").strip() if env_name else ""
        if env_value:
            return env_value, "ambiente"
        if field.default is not None:
            return field.default, "padrão"
        return None, None

    def get(self, name: str) -> str | None:
        return self.resolve(name)[0]

    def get_bool(self, name: str) -> bool:
        return (self.get(name) or "").lower() == "true"

    def lookup_env(self, env_name: str) -> str | None:
        """Valor efetivo pelo nome da variável de ambiente (para quem já lia o ambiente)."""
        field = FIELD_BY_ENV.get(env_name)
        return self.get(field.name) if field else os.getenv(env_name)

    def update(self, changes: dict[str, Any]) -> None:
        """Grava os campos dados. Valor vazio ou None apaga o salvo (volta ao ambiente)."""
        clean: dict[str, str | None] = {}
        for name, value in changes.items():
            field = FIELD_BY_NAME.get(name)
            if field is None:
                raise ValueError(f"campo desconhecido: {name}")
            if value is None or (isinstance(value, str) and not value.strip()):
                clean[name] = None
            elif isinstance(value, bool) and field.kind == "bool":
                clean[name] = "true" if value else "false"
            elif isinstance(value, str):
                clean[name] = _validate(field, value)
            else:
                raise ValueError(f"{field.label}: valor inválido")
        with self._lock:
            data = dict(self._saved)
            for name, value in clean.items():
                if value is None:
                    data.pop(name, None)
                else:
                    data[name] = value
            self._write(data)
            self._saved = data

    def public_view(self) -> list[dict[str, Any]]:
        """O que o painel mostra: valores comuns por inteiro, chaves só mascaradas."""
        view = []
        for field in FIELDS:
            value, source = self.resolve(field.name)
            view.append(
                {
                    "name": field.name,
                    "label": field.label,
                    "group": field.group,
                    "secret": field.secret,
                    "kind": field.kind,
                    "choices": list(field.choices),
                    "env": field.env
                    or provider_key_env(self.get("llm_model") or "")
                    or "variável do provedor",
                    "configured": bool(value),
                    "source": source,
                    "value": (mask(value) if value else None) if field.secret else value,
                }
            )
        return view
