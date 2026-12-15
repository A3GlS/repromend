# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Acesso ao daemon: o que entra (POST /events) e o que sai (API do painel).

Os eventos custam chamadas de LLM e sobem containers, e o painel mostra código e stack
traces. Por isso:

- com REPROMEND_TOKEN definido, toda rota protegida exige ``Authorization: Bearer <token>``;
- sem token, só clientes da própria máquina (loopback) são atendidos, e só quando o
  cabeçalho Host também é da própria máquina: assim uma página aberta no navegador não
  lê o painel trocando o DNS do próprio domínio para 127.0.0.1 (DNS rebinding).
"""

import hmac
import os
from ipaddress import ip_address

from fastapi import HTTPException, Request

TOKEN_ENV = "REPROMEND_TOKEN"
MIN_TOKEN_LENGTH = 16
_LOOPBACK_NAMES = {"localhost"}


def configured_token() -> str | None:
    return os.getenv(TOKEN_ENV) or None


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def token_problem(token: str | None) -> str | None:
    """Motivo para recusar o token configurado, ou None se ele serve."""
    if token is not None and len(token) < MIN_TOKEN_LENGTH:
        return f"{TOKEN_ENV} precisa ter pelo menos {MIN_TOKEN_LENGTH} caracteres"
    return None


def _host_name(host_header: str) -> str:
    """Cabeçalho Host sem a porta: "[::1]:8787" vira "::1", "localhost:8787" vira "localhost"."""
    if host_header.startswith("["):
        return host_header[1 : host_header.find("]")] if "]" in host_header else host_header
    name, sep, port = host_header.rpartition(":")
    return name if sep and port.isdigit() else host_header


def _bearer(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value:
        return None
    return value.strip()


def require_access(request: Request) -> None:
    """Dependência do FastAPI para as rotas que recebem eventos ou expõem dados."""
    token = configured_token()
    if token is None:
        client_host = request.client.host if request.client else None
        host_header = _host_name(request.headers.get("host", ""))
        if not (is_loopback_host(client_host) and is_loopback_host(host_header)):
            raise HTTPException(
                status_code=403,
                detail=f"Sem {TOKEN_ENV}, o daemon só atende a própria máquina.",
            )
        return

    given = _bearer(request)
    if given is None or not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(
            status_code=401,
            detail="Token ausente ou inválido.",
            headers={"WWW-Authenticate": "Bearer"},
        )


PANEL_HEADER = "x-repromend-panel"


def require_panel_request(request: Request) -> None:
    """Para as ações do painel que mudam algo (salvar chaves, testar conexões).

    Sem token, o daemon confia em quem vem da própria máquina, e o navegador também vem:
    uma página de outro site poderia mandar um POST simples para 127.0.0.1. Um cabeçalho
    próprio obriga o navegador a pedir permissão antes (CORS), e o daemon não concede.
    """
    if request.headers.get(PANEL_HEADER) != "1":
        raise HTTPException(status_code=403, detail="Use o painel do ReproMend para esta ação.")
