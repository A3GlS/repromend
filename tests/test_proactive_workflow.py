# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.
"""Validação estrutural do workflow reutilizável `.github/workflows/repromend-proactive.yml`."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "repromend-proactive.yml"
EXAMPLE_PATH = REPO_ROOT / "examples" / "proactive" / "README.md"


def test_reusable_workflow_contract_and_security() -> None:
    data = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    # PyYAML 1.1 interpreta a chave `on` sem aspas como True.
    triggers = data.get("on", data.get(True))
    assert "workflow_call" in triggers

    call = triggers["workflow_call"]
    assert "model" in call["inputs"]
    assert "python-version" in call["inputs"]
    assert "llm_api_key" in call["secrets"]
    assert call["inputs"]["repromend-ref"]["required"] is True
    assert "default" not in call["inputs"]["repromend-ref"]

    assert data["permissions"] == {"contents": "read", "pull-requests": "write"}

    job = next(iter(data["jobs"].values()))
    steps = job["steps"]

    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0

    audit_step = next(s for s in steps if "repromend audit-pr" in str(s.get("run", "")))
    assert "secrets." not in audit_step["run"]
    assert audit_step["env"]["LLM_API_KEY"] == "${{ secrets.llm_api_key }}"
    assert "--comment" in audit_step["run"]
    # Dados do evento entram por variável de ambiente, nunca interpolados no script.
    assert "${{" not in audit_step["run"]
    assert audit_step["env"]["BASE_SHA"] == "${{ github.event.pull_request.base.sha }}"
    assert audit_step["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
    assert audit_step["env"]["PR_NUMBER"] == "${{ github.event.pull_request.number }}"

    install = next(s for s in steps if "pip install" in str(s.get("run", "")))
    assert "@main" not in install["run"] and "${{" not in install["run"]
    assert install["env"]["REPROMEND_REF"] == "${{ inputs.repromend-ref }}"


def test_proactive_example_readme_exists_and_references_workflow() -> None:
    text = EXAMPLE_PATH.read_text(encoding="utf-8")
    assert "repromend-proactive.yml" in text
    assert "llm_api_key" in text
