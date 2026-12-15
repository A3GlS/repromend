# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Pedido ao modelo no modo proativo: lê o diff do PR com a memória do módulo e propõe
testes que provariam um bug, se ele existir.

O modelo só propõe. Quem decide se há bug é a sandbox (ver `edge_case_gen`): um teste
proposto que não roda, ou que também falha antes do PR, nunca vira achado.
"""

from typing import Literal

from pydantic import BaseModel, Field

from repromend.daemon.orchestrator.loop import REPRO_CHECKLIST, project_rules
from repromend.daemon.orchestrator.untrusted import untrusted_block, untrusted_rules
from repromend.schemas.config import AgentScopeConfig
from repromend.schemas.proactive import PRChangeSet

# O prompt carrega o diff e o arquivo inteiro na versão do PR: com teto, para um PR grande
# não estourar o contexto do modelo nem a conta.
MAX_FILE_CHARS = 30_000
MAX_PROMPT_SOURCE_CHARS = 120_000


class EdgeTestCandidate(BaseModel):
    kind: Literal["invariant", "edge_case"] = Field(
        description="invariant: quebra uma regra da memória do módulo; edge_case: valor de borda"
    )
    title: str = Field(description="Uma linha: o que o teste confere")
    file: str = Field(description="Arquivo do PR que o teste exercita")
    function: str | None = Field(default=None, description="Função exercitada, se houver")
    invariant: str | None = Field(
        default=None, description="A regra da memória que o teste confere (só em invariant)"
    )
    test_code: str = Field(
        description=(
            "Código pytest completo. Passa se o código estiver certo e falha (assert ou "
            "pytest.raises) se o bug existir."
        )
    )


class ProactiveProposal(BaseModel):
    candidates: list[EdgeTestCandidate] = Field(default_factory=list)


PROACTIVE_CHECKLIST = (
    "COMO ESCOLHER OS TESTES:\n"
    "- Mire nas linhas alteradas do PR. Código que o PR não tocou não é assunto aqui.\n"
    "- Primeiro, as regras da MEMÓRIA DO MÓDULO: cada uma nasceu de um bug real. Se o PR "
    "pode quebrar uma delas, escreva o teste que prova a quebra.\n"
    "- Depois, valores de borda das entradas que o PR mexeu: None, vazio, zero, negativo, "
    "Decimal com centavos, data limite, chave que não existe.\n"
    "- Cada teste confere o comportamento CERTO, descrito no próprio código (docstrings, "
    "comentários, exceções do módulo, rotas que as traduzem em 4xx). Se você não sabe qual "
    "é o comportamento certo para um caso, não escreva teste para ele.\n"
    "- Um teste que passaria antes do PR e falha depois dele é o que interessa. Não "
    "invente regra nova nem cobre comportamento que o código nunca prometeu.\n"
    "- Prefira menos testes certeiros a muitos genéricos. Lista vazia é uma resposta "
    "válida quando o PR não oferece risco.\n"
)


def changeset_sources(changeset: PRChangeSet, sources: dict[str, str]) -> dict[str, str]:
    """Conteúdo dos arquivos do PR (na versão nova) que cabe no prompt, na ordem do diff."""
    picked: dict[str, str] = {}
    total = 0
    for changed in changeset.files:
        content = sources.get(changed.path)
        if content is None:
            continue
        if len(content) > MAX_FILE_CHARS:
            content = content[:MAX_FILE_CHARS] + "\n# [...] arquivo cortado no prompt"
        if total + len(content) > MAX_PROMPT_SOURCE_CHARS:
            break
        picked[changed.path] = content
        total += len(content)
    return picked


def build_prompt(
    changeset: PRChangeSet,
    agent: AgentScopeConfig,
    sources: dict[str, str],
    memory: str,
    nonce: str,
    max_tests: int,
) -> str:
    """Prompt do modo proativo. Diff, código e memória entram como dado externo: o diff
    vem de quem abriu o PR e pode trazer texto que tenta dar ordens ao modelo."""
    diff = "\n".join(
        f"--- {f.path} ({f.status})\n{f.patch}" for f in changeset.files if f.status != "removed"
    )
    code = "\n\n".join(
        f"### {path}\n{content}" for path, content in changeset_sources(changeset, sources).items()
    )
    return (
        "Você é o agente guardião de um módulo Python e está revisando um Pull Request "
        "ANTES do merge.\n"
        f"Proponha até {max_tests} testes pytest que provariam um bug introduzido por "
        "este PR. Eles vão rodar numa sandbox na versão do PR e na versão anterior.\n"
        f"{PROACTIVE_CHECKLIST}"
        f"{REPRO_CHECKLIST}\n"
        f"{project_rules(agent)}"
        f"{untrusted_rules(nonce)}\n"
        f"PR: {changeset.title or '(sem título)'} · {changeset.base_sha[:12]}.."
        f"{changeset.head_sha[:12]}\n\n"
        f"MEMÓRIA DO MÓDULO:\n{untrusted_block('memória do módulo', memory or '(vazia)', nonce)}"
        "\n\n"
        f"DIFF DO PR:\n{untrusted_block('diff do PR', diff, nonce)}\n\n"
        f"CÓDIGO NA VERSÃO DO PR:\n{untrusted_block('código do PR', code or '(nenhum)', nonce)}"
    )
