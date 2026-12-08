"""Módulo de integração VCS para abertura de Pull Requests auditáveis (v0.2)."""

from codeguard.daemon.orchestrator.loop import HealingOutcome
from codeguard.schemas.events import ErrorEvent


def build_pr_description(agent_name: str, event: ErrorEvent, outcome: HealingOutcome) -> str:
    """Gera o corpo Markdown estruturado para o Pull Request do incidente."""
    modified_list = "\n".join(f"- `{path}`" for path in sorted(outcome.patches))
    return (
        f"## CodeGuard Autofix — `{agent_name}`\n\n"
        f"**Incidente:** `{event.event_id}` (`{event.fingerprint}`)\n"
        f"**Exceção:** `{event.exception_type}: {event.exception_message}`\n"
        f"**Origem:** `{event.culprit_file}:{event.culprit_function}`\n"
        f"**Iterações na sandbox:** {outcome.iterations_used}\n\n"
        f"### Causa Raiz\n{outcome.root_cause or 'N/A'}\n\n"
        f"### Invariante Aprendido (Memória do Módulo)\n"
        f"> {outcome.learned_invariant or 'N/A'}\n\n"
        f"### Arquivos Incluídos (Teste de Regressão + Patch)\n{modified_list}\n\n"
        "---\n"
        "*Validado em sandbox Docker isolada (rede interna + Postgres efêmero). "
        "Revisão humana obrigatória (`auto_merge: false`).*\n"
    )
