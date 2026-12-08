# Política de Segurança

O **CodeGuard Agent** interage com stack traces de runtime, código-fonte e automação de Pull Requests. Por isso, segurança é requisito de primeira classe.

## Controles ativos na fase inicial (v0.2)

- **Sanitização na borda (SDK):** `codeguard.sdk.sanitizer` redige recursivamente chaves sensíveis (`password`, `token`, `authorization`, `cpf`, `cnpj`, `api_key`, etc.) antes do payload sair da aplicação alvo.
- **Montagem somente leitura:** O repositório alvo é montado como `:ro` no daemon; toda modificação ocorre em um clone temporário descartável.
- **Isolamento de rede da sandbox:** Containers de validação sobem em rede Docker efêmera `internal=True` (sem saída para a internet), com `cap_drop=["ALL"]`, `pids_limit=128` e limites de CPU/RAM.
- **Guardrails de escrita:** O orquestrador rejeita modificações fora de `owner_paths`, caminhos com *path traversal* (`..`) ou acima de `max_files_modified`.
- **Human-in-the-Loop:** `auto_merge` é `false` por padrão; toda correção passa por revisão humana em Pull Request.

## Reportando vulnerabilidades

Não abra Issues públicas para falhas de segurança (como *prompt injection* na sandbox, vazamento de PII ou escape de escopo). Reporte diretamente via **GitHub Security Advisories** do repositório.
