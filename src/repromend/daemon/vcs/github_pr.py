# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto

"""Integração VCS com PyGithub para abertura de Pull Requests auditáveis."""

import os
from pathlib import Path

from pydantic import BaseModel

from repromend.daemon.orchestrator.loop import HealingOutcome
from repromend.daemon.scope.ast_mapper import normalize_repo_path
from repromend.schemas.config import AgentScopeConfig, SandboxConfig
from repromend.schemas.events import ErrorEvent


class PRResult(BaseModel):
    created: bool
    dry_run: bool = False
    branch_name: str
    pr_url: str | None = None
    pr_number: int | None = None
    draft_path: str | None = None
    message: str


def build_branch_name(agent_name: str, event: ErrorEvent) -> str:
    safe_agent = "".join(c if c.isalnum() or c in "-_" else "-" for c in agent_name.lower())
    return f"repromend/{safe_agent}/{event.fingerprint[:8]}-{event.event_id[:6]}"


def build_pr_title(agent_name: str, event: ErrorEvent) -> str:
    return f"fix({agent_name}): resolve {event.exception_type} in {event.culprit_function}"


def build_validation_note(
    agent: AgentScopeConfig | None = None, sandbox: SandboxConfig | None = None
) -> str:
    """Rodapé do PR: diz só o que a sandbox de fato usou (rede, banco e etapas rodadas)."""
    if sandbox is None:
        environment = "sandbox Docker isolada"
    else:
        details = ["com acesso à rede" if sandbox.network_access else "sem acesso à rede"]
        details.append("PostgreSQL efêmero" if sandbox.postgres else "sem banco de dados")
        environment = f"sandbox Docker isolada ({', '.join(details)})"
    if agent is None:
        return f"Validado em {environment}."
    stages = []
    if agent.lint_command:
        stages.append("lint")
    stages.append("teste de reprodução")
    stages.append("testes unitários")
    if agent.test_commands.contract:
        stages.append("testes de contrato")
    listed = ", ".join(stages[:-1]) + f" e {stages[-1]}"
    return f"Validado em {environment}: {listed}."


def build_pr_description(
    agent_name: str,
    event: ErrorEvent,
    outcome: HealingOutcome,
    agent: AgentScopeConfig | None = None,
    sandbox: SandboxConfig | None = None,
) -> str:
    """Gera o corpo Markdown estruturado para o Pull Request do incidente."""
    modified_list = "\n".join(f"- `{path}`" for path in sorted(outcome.patches))
    return (
        f"## ReproMend Autofix — `{agent_name}`\n\n"
        f"**Incidente:** `{event.event_id}` (`{event.fingerprint}`)\n"
        f"**Exceção:** `{event.exception_type}: {event.exception_message}`\n"
        f"**Origem:** `{event.culprit_file}:{event.culprit_function}`\n"
        f"**Iterações na sandbox:** {outcome.iterations_used}\n\n"
        f"### Causa Raiz\n{outcome.root_cause or 'N/A'}\n\n"
        f"### Invariante Aprendido (Memória do Módulo)\n"
        f"> {outcome.learned_invariant or 'N/A'}\n\n"
        f"### Arquivos Incluídos (Teste de Regressão + Patch)\n{modified_list}\n\n"
        "---\n"
        f"*{build_validation_note(agent, sandbox)} Revisão humana obrigatória: o ReproMend "
        "nunca faz merge.*\n"
    )


class GitHubPRCreator:
    def __init__(
        self,
        token: str | None = None,
        repo_full_name: str | None = None,
        base_branch: str | None = None,
        dry_run: bool | None = None,
        drafts_dir: str | Path = ".repromend/pr_drafts",
    ) -> None:
        self.token = token if token is not None else os.getenv("GITHUB_TOKEN")
        self.repo_full_name = (
            repo_full_name if repo_full_name is not None else os.getenv("GITHUB_REPO")
        )
        self.base_branch = base_branch or os.getenv("GITHUB_BASE_BRANCH", "main")
        self.dry_run = (
            dry_run
            if dry_run is not None
            else os.getenv("REPROMEND_PR_DRY_RUN", "false").lower() == "true"
        )
        self.drafts_dir = Path(drafts_dir)

    def create_fix_pr(
        self,
        agent_name: str,
        event: ErrorEvent,
        outcome: HealingOutcome,
        agent: AgentScopeConfig | None = None,
        sandbox: SandboxConfig | None = None,
    ) -> PRResult:
        branch_name = build_branch_name(agent_name, event)
        title = build_pr_title(agent_name, event)
        body = build_pr_description(agent_name, event, outcome, agent, sandbox)

        if outcome.status != "fixed" or not outcome.patches:
            return PRResult(
                created=False,
                dry_run=self.dry_run,
                branch_name=branch_name,
                message=f"PR ignorado: outcome.status='{outcome.status}' sem patches válidos.",
            )

        if self.dry_run or not self.token or not self.repo_full_name:
            draft_file = self._write_local_draft(event.event_id, branch_name, title, body, outcome)
            reason = (
                "Modo dry-run ativo."
                if self.dry_run
                else "GITHUB_TOKEN ou GITHUB_REPO não configurados."
            )
            return PRResult(
                created=False,
                dry_run=True,
                branch_name=branch_name,
                draft_path=str(draft_file),
                message=f"{reason} Rascunho salvo localmente em {draft_file}.",
            )

        from github import Auth, Github, GithubException, UnknownObjectException

        gh = Github(auth=Auth.Token(self.token))
        repo = gh.get_repo(self.repo_full_name)

        base_ref = repo.get_git_ref(f"heads/{self.base_branch}")
        repo.create_git_ref(ref=f"refs/heads/{branch_name}", sha=base_ref.object.sha)

        for rel_path, content in sorted(outcome.patches.items()):
            # Só o prefixo "./": lstrip("./") tirava o ponto de ".github/" e de ".env".
            clean_path = normalize_repo_path(rel_path)
            commit_msg = f"fix({agent_name}): update {clean_path} for incident {event.event_id[:8]}"
            try:
                existing = repo.get_contents(clean_path, ref=branch_name)
                if isinstance(existing, list):
                    raise ValueError(f"Caminho aponta para diretório no GitHub: {clean_path}")
                repo.update_file(
                    path=clean_path,
                    message=commit_msg,
                    content=content,
                    sha=existing.sha,
                    branch=branch_name,
                )
            except UnknownObjectException:
                repo.create_file(
                    path=clean_path,
                    message=commit_msg,
                    content=content,
                    branch=branch_name,
                )

        pr = repo.create_pull(
            title=title,
            body=body,
            head=branch_name,
            base=self.base_branch,
        )

        try:
            pr.add_to_labels("repromend", "automated-fix")
        except GithubException:
            # Labels opcionais não devem falhar a abertura do PR
            pass

        return PRResult(
            created=True,
            dry_run=False,
            branch_name=branch_name,
            pr_url=pr.html_url,
            pr_number=pr.number,
            message=f"Pull Request #{pr.number} aberto com sucesso.",
        )

    def _write_local_draft(
        self,
        event_id: str,
        branch_name: str,
        title: str,
        body: str,
        outcome: HealingOutcome,
    ) -> Path:
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        draft_path = self.drafts_dir / f"pr_{event_id}.md"
        sections = [
            f"# {title}",
            f"**Branch sugerida:** `{branch_name}`",
            "",
            body,
            "## Conteúdo dos Patches Validados",
        ]
        for rel_path, content in sorted(outcome.patches.items()):
            sections.append(f"\n### `{rel_path}`\n```python\n{content}\n```")
        draft_path.write_text("\n".join(sections), encoding="utf-8")
        return draft_path
