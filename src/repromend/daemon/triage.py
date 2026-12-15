# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Triagem antes do ciclo: separa falhas de terceiros de bugs no código.

Timeout numa API de parceiro, limite de requisições, provedor fora do ar ou banco
gerenciado pausado não são bugs: não adianta reproduzir num teste nem abrir PR. Aqui eles
viram um diagnóstico com a ação a tomar (que vai para o painel e para o alerta), sem
gastar chamadas ao modelo nem containers.

As regras são determinísticas e olham a cadeia de exceções que o SDK envia: tipo e
módulo de cada exceção, mensagem, URL chamada e status HTTP. Os serviços declarados em
`external_services` (agent-scope.yaml) vêm antes das regras prontas.
"""

import re
from dataclasses import dataclass
from fnmatch import fnmatch
from urllib.parse import urlsplit

from repromend.schemas.config import ExternalServiceConfig, ScopeFileConfig
from repromend.schemas.events import ErrorEvent, ExceptionInfo, ExternalDiagnosis

HTTP_LIBS = {"httpx", "httpcore", "requests", "urllib3", "aiohttp"}
DB_LIBS = {"psycopg", "psycopg2", "psycopg_pool", "sqlalchemy", "asyncpg", "pg8000"}
NETWORK_FRAME_LIBS = HTTP_LIBS | DB_LIBS | {"socket.py", "ssl.py", "anyio", "asyncio"}

CONNECTION_BUILTINS = {
    "ConnectionError",
    "ConnectionRefusedError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "gaierror",
}
CONNECTION_WORDS = (
    "connect",
    "connection",
    "nameresolution",
    "proxyerror",
    "remoteprotocolerror",
    "serverdisconnected",
    "networkerror",
    "readerror",
    "writeerror",
)
DB_UNREACHABLE = re.compile(
    r"could not connect to server|connection refused|connection timed out|timeout expired"
    r"|could not translate host name|server closed the connection unexpectedly"
    r"|connection to server at .* failed|tenant or user not found"
    r"|the database system is (starting up|shutting down|in recovery mode)"
    r"|too many connections|remaining connection slots are reserved|no route to host"
    r"|network is unreachable|ssl syscall error|connect call failed"
    r"|terminating connection due to administrator command",
    re.IGNORECASE,
)
DB_UNREACHABLE_TYPES = {
    "ConnectionDoesNotExistError",
    "CannotConnectNowError",
    "TooManyConnectionsError",
    "ConnectionFailureError",
}
HTTP_STATUS_IN_MESSAGE = (
    re.compile(r"'(\d{3})[^']*' for url"),  # httpx.HTTPStatusError
    re.compile(r"^(\d{3}) (?:Client|Server) Error"),  # requests.HTTPError
)
HOST_IN_MESSAGE = (
    re.compile(r"https?://([^/\s'\"<>]+)"),
    re.compile(r"host='([^']+)'"),
    re.compile(r'(?:server at|host name) "([^"]+)"'),
)
SUPABASE_HOSTS = ("*.supabase.co", "*.supabase.com", "supabase.co", "supabase.com")
SUPABASE_ACTION = (
    "No plano gratuito, o Supabase pausa projetos sem uso: abra o painel "
    "(supabase.com/dashboard) e reative o projeto. Se ele não estiver pausado, confira o "
    "limite de conexões e a página de status do Supabase."
)


@dataclass(frozen=True)
class _Hit:
    category: str
    rule: str
    status: int | None = None


def _chain(event: ErrorEvent) -> list[ExceptionInfo]:
    top = ExceptionInfo(
        type=event.exception_type,
        module=event.exception_module,
        message=event.exception_message,
        url=event.exception_url,
        status_code=event.exception_status_code,
    )
    return [top, *event.causes]


def _root(module: str | None) -> str:
    return (module or "").split(".")[0]


def _qualified(info: ExceptionInfo) -> str:
    return f"{info.module}.{info.type}" if info.module else info.type


def _status_code(info: ExceptionInfo) -> int | None:
    """Status HTTP de uma resposta de terceiro, ou None.

    Só vale para exceções de bibliotecas HTTP ou que carregam a URL chamada: uma exceção
    da própria aplicação com um atributo `status = 500` não é um provedor fora do ar.
    """
    for pattern in HTTP_STATUS_IN_MESSAGE:
        found = pattern.search(info.message or "")
        if found:
            return int(found.group(1))
    if info.status_code is not None and (_root(info.module) in HTTP_LIBS or info.url):
        return info.status_code
    return None


def _host_of(text: str) -> str | None:
    try:
        host = urlsplit(text if "//" in text else f"//{text}").hostname
    except ValueError:
        return None
    return host.lower() if host else None


def hosts_of(event: ErrorEvent) -> list[str]:
    """Hosts envolvidos no erro: URLs chamadas e hosts citados nas mensagens."""
    found: list[str] = []
    for info in _chain(event):
        candidates = [info.url] if info.url else []
        for pattern in HOST_IN_MESSAGE:
            candidates.extend(pattern.findall(info.message or ""))
        for candidate in candidates:
            host = _host_of(candidate)
            if host and host not in found:
                found.append(host)
    return found


def _network_frames(event: ErrorEvent) -> bool:
    for frame in event.frames:
        if frame.filename.startswith("<external>/"):
            first = frame.filename.removeprefix("<external>/").split("/")[0]
            if first in NETWORK_FRAME_LIBS:
                return True
    return False


def _db_evidence(event: ErrorEvent, chain: list[ExceptionInfo]) -> bool:
    if any(_root(info.module) in DB_LIBS for info in chain):
        return True
    return any(
        frame.filename.removeprefix("<external>/").split("/")[0] in DB_LIBS
        for frame in event.frames
        if frame.filename.startswith("<external>/")
    )


def detect_failure(event: ErrorEvent) -> _Hit | None:
    """Regras prontas: a exceção é uma falha de rede, de disponibilidade ou de acesso?"""
    chain = _chain(event)
    network = _network_frames(event)
    db = _db_evidence(event, chain)

    for info in chain:
        status = _status_code(info)
        if status == 429 or "too many requests" in (info.message or "").lower():
            return _Hit("rate_limit", f"HTTP 429 ({_qualified(info)})", 429)
        if status in (401, 403):
            return _Hit("access_denied", f"HTTP {status} ({_qualified(info)})", status)
        if status in (500, 502, 503, 504):
            return _Hit("unavailable", f"HTTP {status} ({_qualified(info)})", status)

    for info in chain:
        name = info.type
        lowered = name.lower()
        root = _root(info.module)
        if root in DB_LIBS or name in DB_UNREACHABLE_TYPES:
            if name in DB_UNREACHABLE_TYPES or DB_UNREACHABLE.search(info.message or ""):
                return _Hit("database", f"banco inacessível ({_qualified(info)})")
            continue
        if root in HTTP_LIBS and "timeout" in lowered:
            return _Hit("timeout", f"timeout ({_qualified(info)})")
        if name in ("TimeoutError", "timeout") and (network or db):
            return _Hit("database" if db else "timeout", f"timeout ({_qualified(info)})")
        if name in CONNECTION_BUILTINS or (
            root in HTTP_LIBS and any(word in lowered for word in CONNECTION_WORDS)
        ):
            category = "database" if db else "connection"
            return _Hit(category, f"falha de conexão ({_qualified(info)})")
    return None


def _type_matches(chain: list[ExceptionInfo], patterns: list[str]) -> bool:
    for info in chain:
        names = {info.type, _qualified(info), f"{_root(info.module)}.{info.type}"}
        if any(pattern in names for pattern in patterns):
            return True
    return False


def _declared_match(
    service: ExternalServiceConfig,
    chain: list[ExceptionInfo],
    hosts: list[str],
    hit: _Hit | None,
) -> str | None:
    """Devolve o host casado ('' se o serviço não declara hosts) ou None se não casou."""
    matched_host: str | None = ""
    if service.hosts:
        patterns = [pattern.lower() for pattern in service.hosts]
        matched_host = next(
            (h for h in hosts if any(fnmatch(h, pattern) for pattern in patterns)), None
        )
        if matched_host is None:
            return None
    if service.exception_types and not _type_matches(chain, service.exception_types):
        return None
    if service.message_contains:
        messages = " \n".join(info.message or "" for info in chain).lower()
        if not any(piece.lower() in messages for piece in service.message_contains):
            return None
    if not (service.exception_types or service.message_contains) and hit is None:
        # Só hosts: precisa ser uma falha de verdade, não qualquer erro que cite o host.
        return None
    return matched_host


def _who(host: str | None) -> str:
    return f"o serviço {host}" if host else "o serviço externo"


def _to_who(host: str | None) -> str:
    return f"ao serviço {host}" if host else "ao serviço externo"


def _builtin_text(hit: _Hit, host: str | None) -> tuple[str, str]:
    who = _who(host)
    if hit.category == "rate_limit":
        return (
            f"{who.capitalize()} recusou a chamada por excesso de requisições "
            "(HTTP 429, limite de uso).",
            "Não é bug no código. Espere o limite liberar ou reduza a frequência das "
            "chamadas; se o bloqueio continuar, peça a liberação ao suporte do provedor.",
        )
    if hit.category == "access_denied":
        return (
            f"{who.capitalize()} recusou o acesso (HTTP {hit.status}).",
            "Confira se a chave ou o token do serviço continua válido. Se estiver certo, o "
            "provedor pode ter bloqueado o acesso: fale com o suporte dele.",
        )
    if hit.category == "unavailable":
        return (
            f"{who.capitalize()} respondeu com erro HTTP {hit.status}.",
            "O problema está do lado do provedor. Acompanhe a página de status dele e tente "
            "de novo mais tarde; se continuar, abra um chamado no suporte.",
        )
    if hit.category == "timeout":
        return (
            f"A chamada {_to_who(host)} passou do tempo limite.",
            "Verifique se o serviço está no ar e se algum limite de requisições está sendo "
            "atingido. Se ele fica lento com frequência, vale tratar o timeout no código "
            "(nova tentativa com espera e mensagem amigável).",
        )
    if hit.category == "database":
        where = f" ({host})" if host else ""
        return (
            f"A aplicação não conseguiu falar com o banco de dados{where}.",
            "Verifique se o banco está no ar e aceitando conexões (limite de conexões, "
            "credenciais e rede).",
        )
    return (
        f"Não foi possível conectar {_to_who(host)}.",
        "Verifique a internet do servidor, o endereço configurado e se o serviço está no ar.",
    )


def _is_supabase(event: ErrorEvent, hosts: list[str]) -> bool:
    if any(fnmatch(h, pattern) for h in hosts for pattern in SUPABASE_HOSTS):
        return True
    return "tenant or user not found" in event.exception_message.lower() or any(
        "tenant or user not found" in (c.message or "").lower() for c in event.causes
    )


def external_fingerprint(diagnosis: ExternalDiagnosis) -> str:
    """Chave de cooldown: um aviso por serviço e tipo de falha, venha de onde vier no código."""
    return f"external:{diagnosis.service}:{diagnosis.category}"


def triage_event(event: ErrorEvent, config: ScopeFileConfig) -> ExternalDiagnosis | None:
    """Diagnóstico de falha externa, ou None quando o erro deve seguir para o agente."""
    chain = _chain(event)
    hosts = hosts_of(event)
    hit = detect_failure(event)

    for service in config.external_services:
        matched = _declared_match(service, chain, hosts, hit)
        if matched is None:
            continue
        host = matched or (hosts[0] if hosts else None)
        default_diagnosis = _builtin_text(hit, host)[0] if hit else None
        return ExternalDiagnosis(
            service=service.name,
            category=hit.category if hit else "declared",
            diagnosis=service.diagnosis or default_diagnosis or f"Falha em {service.name}.",
            action=service.action,
            host=host,
            rule=f"external_services: {service.name}",
        )

    if hit is None or not config.builtin_external_rules:
        return None
    host = hosts[0] if hosts else None
    diagnosis, action = _builtin_text(hit, host)
    service_name = host or ("Banco de dados" if hit.category == "database" else "Serviço externo")
    if _is_supabase(event, hosts) and hit.category != "access_denied":
        service_name, action = "Supabase", SUPABASE_ACTION
    return ExternalDiagnosis(
        service=service_name,
        category=hit.category,
        diagnosis=diagnosis,
        action=action,
        host=host,
        rule=f"regra pronta: {hit.rule}",
    )
