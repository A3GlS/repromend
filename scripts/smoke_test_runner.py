# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

import sys
from pathlib import Path

from repromend.daemon.sandbox.runner import SandboxRunner
from repromend.schemas.config import load_scope_config


def main() -> None:
    if len(sys.argv) < 2:
        print("Uso: python scripts/smoke_test_runner.py <caminho_do_repo_erp>")
        sys.exit(1)

    erp_repo = Path(sys.argv[1]).resolve()
    config = load_scope_config(erp_repo / "agent-scope.yaml")
    agent = config.agents[0]

    runner = SandboxRunner(erp_repo)
    print(f"Executando smoke test na sandbox para o agente '{agent.name}'...")

    result = runner.run_validation(
        sandbox_cfg=config.sandbox,
        agent_cfg=agent,
        commit_sha="HEAD",
    )

    print(
        f"Run ID: {result.run_id} | Sucesso: {result.success} | Etapa falha: {result.failed_stage}"
    )
    for step in result.executions:
        print(f"\n$ {step.command} (exit={step.exit_code}, {step.duration_seconds}s)")
        if step.stdout:
            print(step.stdout[:1000])
        if step.stderr:
            print("STDERR:", step.stderr[:1000])


if __name__ == "__main__":
    main()
