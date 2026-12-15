# Painel

O painel é a página `/ui` do daemon: incidentes com a linha do tempo do ciclo RED/GREEN e a aba Conexões, onde se configuram o modelo, o GitHub e os alertas.

## Como abrir

Num terminal, na pasta do ReproMend, com o Docker rodando:

```powershell
.\.venv\Scripts\Activate.ps1
$env:REPROMEND_REPO_PATH = "C:\caminho\do\seu-app"
$env:REPROMEND_STATE_DIR = "$HOME\.repromend\seu-app"
repromend serve
```

O terminal mostra o endereço do painel, `http://127.0.0.1:8787/ui` (com `--port`, a porta muda). Se o daemon tem `REPROMEND_TOKEN`, o painel pede o token uma vez por aba.

A tela atual fica no endereço (`#incidents/<id>`, `#connections/github`): recarregar a página ou usar o botão voltar mantém você onde estava.

## O que se configura nele

O que você salva em Conexões vale mais que as variáveis de ambiente e fica em `settings.json`, na pasta de estado. As chaves não voltam ao navegador: o painel mostra só os 4 últimos caracteres. O modelo vai no formato `provedor/modelo`, como `gemini/gemini-3.5-flash`.

O `repromend replay` e o `repromend alert-test` não leem o `settings.json`: rodam só com as variáveis de ambiente.

O passo a passo completo, do clone ao primeiro incidente, está no [README](../README.md#começando-powershell).
