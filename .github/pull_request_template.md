## O que muda

<!-- Uma ou duas frases: o que este PR faz e por quê. Se fecha uma issue: "Fecha #123". -->

## Como testei

<!-- Comandos que você rodou e o que viu. Mudança no painel: um print ajuda muito. -->

- [ ] `ruff check .` e `mypy src` sem erros
- [ ] `pytest -q` passando, com teste novo para o que mudou
- [ ] Mudança no painel: abri o `/ui` e conferi no tema escuro e no claro

## Segurança

O ReproMend roda código gerado por modelo e lê erros de produção. Marque o que vale:

- [ ] Não enfraquece os guardrails, o isolamento da sandbox (rede interna, sem privilégios) nem o `auto_merge` desligado por padrão
- [ ] Nada de fora (payload de erro, diff, resposta do modelo) vira instrução ou comando sem passar pelas marcações de dado externo
- [ ] Nenhuma chave, token ou dado pessoal em código, teste ou log
