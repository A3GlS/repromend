# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

"""Modo manual do LLM (`LLM_MODEL=manual/...`): uma pessoa ou outro agente responde.

Cada chamada grava `<NN>-<Schema>.prompt.md` em `<state_dir>/llm/<event_id>/` e espera o
arquivo `<NN>-<Schema>.response.json` com o JSON do schema. Resposta inválida é renomeada
para `.rejected-<k>.json`, o erro vai para `<NN>-<Schema>.error.txt` e a espera continua.
Serve para pilotos sem crédito de API e para afinar prompts: tudo fica gravado.
"""

import json
import logging
import time
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

SchemaT = TypeVar("SchemaT", bound=BaseModel)

MANUAL_MODEL_PREFIX = "manual/"

log = logging.getLogger("repromend.llm.manual")


def is_manual_model(model: str) -> bool:
    return model.startswith(MANUAL_MODEL_PREFIX)


class ManualLLMExchange:
    def __init__(
        self,
        exchange_dir: Path,
        timeout_seconds: float = 3600,
        poll_seconds: float = 1.0,
    ) -> None:
        self.exchange_dir = exchange_dir
        self.timeout_seconds = timeout_seconds
        self.poll_seconds = poll_seconds
        self._close_stale_prompts()

    def _close_stale_prompts(self) -> None:
        """Pedidos sem resposta de um ciclo anterior (daemon reiniciado no meio).

        O ciclo retomado recomeça e numera pedidos novos; uma resposta gravada no pedido
        antigo seria ignorada. O aviso aparece no painel, junto do pedido.
        """
        if not self.exchange_dir.is_dir():
            return
        for prompt in self.exchange_dir.glob("*.prompt.md"):
            stem = prompt.name.removesuffix(".prompt.md")
            response = self.exchange_dir / f"{stem}.response.json"
            error = self.exchange_dir / f"{stem}.error.txt"
            if not response.exists() and not error.exists():
                error.write_text(
                    "Este pedido ficou sem resposta: o ciclo foi interrompido (daemon "
                    "reiniciado) e recomeçou. Responda o pedido mais novo.",
                    encoding="utf-8",
                )

    def ask(self, system: str, prompt: str, schema: type[SchemaT]) -> SchemaT:
        self.exchange_dir.mkdir(parents=True, exist_ok=True)
        number = len(list(self.exchange_dir.glob("*.prompt.md"))) + 1
        stem = f"{number:02d}-{schema.__name__}"
        prompt_file = self.exchange_dir / f"{stem}.prompt.md"
        response_file = self.exchange_dir / f"{stem}.response.json"
        error_file = self.exchange_dir / f"{stem}.error.txt"

        prompt_file.write_text(_render_prompt(system, prompt, schema, response_file), "utf-8")
        log.warning("LLM manual: responda %s em %s", prompt_file, response_file)
        # O operador precisa ver isso no terminal do replay ou do serve.
        print(
            f"[repromend] LLM manual: leia {prompt_file}\n"
            f"[repromend] e grave o JSON em {response_file}",
            flush=True,
        )

        deadline = time.monotonic() + self.timeout_seconds
        last_size = -1
        rejected = 0
        while time.monotonic() < deadline:
            if response_file.is_file():
                size = response_file.stat().st_size
                # Só lê quando o tamanho parou de mudar entre duas olhadas (escrita terminada).
                if size > 0 and size == last_size:
                    raw = response_file.read_text(encoding="utf-8")
                    try:
                        return schema.model_validate_json(raw)
                    except ValidationError as exc:
                        rejected += 1
                        response_file.replace(
                            self.exchange_dir / f"{stem}.response.rejected-{rejected}.json"
                        )
                        error_file.write_text(str(exc), encoding="utf-8")
                        log.warning(
                            "LLM manual: resposta rejeitada (%s); veja %s", stem, error_file
                        )
                        last_size = -1
                        continue
                last_size = size
            time.sleep(self.poll_seconds)

        raise TimeoutError(
            f"LLM manual: sem resposta válida em {response_file} após {self.timeout_seconds}s."
        )


def _render_prompt(system: str, prompt: str, schema: type[BaseModel], response_file: Path) -> str:
    schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False, indent=2)
    return (
        f"# Pedido ao LLM: {schema.__name__}\n\n"
        f"Grave a resposta em `{response_file.name}` (mesma pasta): só o JSON, aderente ao "
        "schema abaixo, sem cercas de código.\n\n"
        f"## Sistema\n\n{system}\n\n"
        f"## Schema\n\n```json\n{schema_json}\n```\n\n"
        f"## Pedido\n\n{prompt}\n"
    )
