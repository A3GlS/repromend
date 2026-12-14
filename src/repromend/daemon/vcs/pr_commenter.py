# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
"""Formatação e publicação de relatórios do modo proativo como comentário em Pull Requests."""

import os
import re
from pathlib import Path

from pydantic import BaseModel

from repromend.daemon.orchestrator.untrusted import md_code, md_text
from repromend.schemas.proactive import ProactiveFinding, ProactiveReport

MAX_EVIDENCE_CHARS = 4_000
MAX_TEST_CODE_CHARS = 8_000

_KIND_LABELS = {
    "invariant": "Invariante",
    "edge_case": "Caso de borda",
    "mutant": "Mutante sobrevivente",
}


class CommentResult(BaseModel):
    posted: bool
    dry_run: bool = False
    comment_url: str | None = None
    draft_path: str | None = None
    message: str


def _safe_filename_part(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in value) or "agente"


def _md_code_block(
    text: str,
    *,
    lang: str = "",
    limit: int = MAX_EVIDENCE_CHARS,
    neutralize_backticks: bool = False,
) -> str:
    """Bloco de código Markdown seguro contra quebra de cerca por crases no conteúdo."""
    clipped = text[:limit].rstrip("\n")
    if neutralize_backticks:
        # Quebra qualquer sequência de 2+ crases na evidência com espaço de largura zero
        # para impedir o fechamento prematuro do bloco em qualquer renderizador Markdown.
        clipped = re.sub(r"`{2,}", lambda m: "\u200b".join(m.group(0)), clipped)
    longest = max((len(run) for run in re.findall(r"`+", clipped)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{lang}\n{clipped}\n{fence}"


def _format_finding(index: int, finding: ProactiveFinding) -> str:
    kind_label = _KIND_LABELS.get(finding.kind, finding.kind)
    location = (
        f"{finding.file}:{finding.function}" if finding.function else finding.file
    )
    lines = [
        f"#### {index}. [{kind_label}] {md_text(finding.title, limit=300)}",
        f"- **Local:** {md_code(location)}",
    ]
    if finding.invariant:
        lines.append(f"- **Invariante:** {md_text(finding.invariant, limit=500)}")
    if finding.test_path:
        lines.append(f"- **Teste:** {md_code(finding.test_path)}")
    if finding.test_code:
        lines.append("")
        lines.append("**Teste gerado:**")
        lines.append(
            _md_code_block(
                finding.test_code,
                lang="python",
                limit=MAX_TEST_CODE_CHARS,
                neutralize_backticks=False,
            )
        )
    lines.append("")
    lines.append("**Evidência da sandbox:**")
    lines.append(
        _md_code_block(
            finding.evidence,
            lang="text",
            limit=MAX_EVIDENCE_CHARS,
            neutralize_backticks=True,
        )
    )
    return "\n".join(lines)


def format_report(report: ProactiveReport) -> str:
    """Gera o Markdown curto do relatório proativo, com toda entrada externa escapada."""
    pr_label = f"PR #{report.pr_number}" if report.pr_number is not None else "análise local"
    base_short = report.base_sha[:8]
    head_short = report.head_sha[:8]

    sections = [
        f"## ReproMend Proativo — {md_code(report.agent_name)}",
        "",
        f"**Escopo analisado:** {pr_label} ({md_code(base_short)}..{md_code(head_short)})",
        f"**Status:** {md_code(report.status)}",
        f"**Resumo:** {md_text(report.summary)}",
        (
            f"**Testes executados:** {report.tests_tried} | "
            f"**Testes descartados:** {report.tests_discarded}"
        ),
    ]

    if report.findings:
        sections.append("")
        sections.append(f"### Achados provados na sandbox ({len(report.findings)})")
        for idx, finding in enumerate(report.findings, start=1):
            sections.append("")
            sections.append(_format_finding(idx, finding))

    sections.extend(
        [
            "",
            "---",
            (
                "*Relatório automático do modo proativo do ReproMend. "
                "Só entram achados provados em sandbox.*"
            ),
        ]
    )
    return "\n".join(sections) + "\n"


def _write_draft(drafts_dir: Path, report: ProactiveReport, body: str) -> Path:
    drafts_dir.mkdir(parents=True, exist_ok=True)
    pr_part = str(report.pr_number) if report.pr_number is not None else "local"
    agent_part = _safe_filename_part(report.agent_name)
    draft_path = drafts_dir / f"proactive_{pr_part}_{agent_part}.md"
    draft_path.write_text(body, encoding="utf-8")
    return draft_path


def post_report(
    report: ProactiveReport,
    *,
    token: str | None = None,
    repo: str | None = None,
    dry_run: bool | None = None,
    drafts_dir: str | Path = ".repromend/pr_drafts",
) -> CommentResult:
    """Publica o relatório como comentário no PR via PyGithub ou salva rascunho local."""
    resolved_token = token if token is not None else os.getenv("GITHUB_TOKEN")
    resolved_repo = repo if repo is not None else os.getenv("GITHUB_REPO")
    resolved_dry_run = (
        dry_run
        if dry_run is not None
        else os.getenv("REPROMEND_PR_DRY_RUN", "false").lower() == "true"
    )
    resolved_drafts = Path(drafts_dir)
    body = format_report(report)

    if report.status == "clean" or not report.findings:
        draft_file = _write_draft(resolved_drafts, report, body)
        return CommentResult(
            posted=False,
            dry_run=resolved_dry_run,
            draft_path=str(draft_file),
            message=(
                f"Relatório '{report.status}' sem achados para comentar. "
                f"Rascunho salvo em {draft_file}."
            ),
        )

    if resolved_dry_run or not resolved_token or not resolved_repo or report.pr_number is None:
        draft_file = _write_draft(resolved_drafts, report, body)
        if resolved_dry_run:
            reason = "Modo dry-run ativo."
        elif report.pr_number is None:
            reason = "Número do PR não informado."
        else:
            reason = "GITHUB_TOKEN ou GITHUB_REPO não configurados."
        return CommentResult(
            posted=False,
            dry_run=True,
            draft_path=str(draft_file),
            message=f"{reason} Rascunho salvo em {draft_file}.",
        )

    from github import Auth, Github

    gh = Github(auth=Auth.Token(resolved_token))
    gh_repo = gh.get_repo(resolved_repo)
    pull = gh_repo.get_pull(report.pr_number)
    comment = pull.create_issue_comment(body)

    return CommentResult(
        posted=True,
        dry_run=False,
        comment_url=getattr(comment, "html_url", None),
        message=f"Comentário publicado no PR #{report.pr_number}.",
    )
