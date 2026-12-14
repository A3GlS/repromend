# Política de Segurança

O **ReproMend** interage com stack traces de runtime, código-fonte e automação de Pull Requests. Por isso, segurança é requisito de primeira classe.

## Controles ativos na fase inicial (v0.2)

- **Acesso ao daemon:** com `REPROMEND_TOKEN` (mínimo 16 caracteres), `POST /events` e a API do painel exigem `Authorization: Bearer <token>`, comparado em tempo constante. Sem token, o daemon só atende a própria máquina e `repromend serve` recusa escutar fora de `127.0.0.1`. O exemplo de Docker Compose publica a porta só em `127.0.0.1` e exige o token.
  - Sem token, além do cliente ser da própria máquina, o cabeçalho `Host` também precisa ser (`127.0.0.1`, `localhost` ou `[::1]`), o que barra *DNS rebinding* a partir do navegador.
  - Atrás de um proxy reverso na mesma máquina, todo acesso chega como local: nesse caso, defina `REPROMEND_TOKEN`.
  - O token viaja em texto puro no HTTP: fora da máquina, use uma rede interna (como a do Compose) ou HTTPS no proxy.
- **Sanitização na borda (SDK):** `repromend.sdk.sanitizer` redige recursivamente chaves sensíveis (`password`, `token`, `authorization`, `cpf`, `cnpj`, `api_key`, etc.) antes do payload sair da aplicação alvo.
- **Repositório alvo intocado:** o daemon não escreve no repositório da aplicação; toda modificação ocorre em um clone temporário descartável. No exemplo de Docker Compose, o repositório é montado como `:ro`. A pasta de estado (`REPROMEND_STATE_DIR`) é a única em que o daemon grava; deixe-a fora do repositório ou no `.gitignore`.
- **Isolamento de rede da sandbox:** Containers de validação sobem em rede Docker efêmera `internal=True` (sem saída para a internet), com `cap_drop=["ALL"]`, `no-new-privileges`, `pids_limit` e limites de CPU/RAM.
  - Nada roda como root: a aplicação usa o usuário do host (no Linux), e o Postgres, o usuário `postgres` da imagem.
- **Dados de fora no prompt:** o evento e a saída da sandbox vão ao modelo marcados como dado externo, com um nonce por ciclo. Cabeçalhos ficam de fora, e o corpo vai cortado. Texto com cara de instrução gera aviso no PR. Título e corpo do PR não renderizam link, imagem, HTML nem menção vindos do erro ou do modelo.
- **Alertas:** e-mail, CPF, CNPJ, cartão, telefone e IP são mascarados antes do webhook (`REPROMEND_ALERT_DETAIL`: `masked`, `minimal` ou `full`).
- **Guardrails de escrita:** O orquestrador rejeita modificações fora de `owner_paths`, caminhos com *path traversal* (`..`) ou acima de `max_files_modified`.
- **Leitura restrita ao repositório:** o `culprit_file` do evento só escolhe agente e só é lido se for um caminho relativo sem `..` que, resolvido, fica dentro do repositório. Antes, `app/x/../../../segredo` casava com `app/x/**` e o arquivo do host ia ao prompt.
- **Configurações do painel:** chaves salvas em Conexões ficam em `settings.json`, na pasta de estado do daemon (permissão 0600 no Linux/macOS), e a API devolve só os 4 últimos caracteres. Salvar e testar conexões exige, além do acesso normal, o cabeçalho `X-ReproMend-Panel`: sem token, o daemon confia na própria máquina, e um site aberto no navegador poderia mandar um POST simples para 127.0.0.1. O cabeçalho próprio obriga o navegador a pedir permissão (CORS), que o daemon não concede. Mensagens de erro dos testes de conexão saem sem as chaves configuradas.
- **Human-in-the-Loop:** `auto_merge` é `false` por padrão; toda correção passa por revisão humana em Pull Request.

## Reportando vulnerabilidades

Não abra Issues públicas para falhas de segurança (como *prompt injection* na sandbox, vazamento de PII ou escape de escopo). Reporte em particular pela aba **Security** do repositório, em [*Report a vulnerability*](https://github.com/Boarreto/repromend/security/advisories/new). Se o formulário não aparecer, abra uma Issue pedindo um contato privado, sem nenhum detalhe da falha.
