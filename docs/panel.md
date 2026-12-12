Como ligar o daemon

Num terminal, a partir da pasta do ReproMend:

.venv\Scripts\Activate.ps1
$env:REPROMEND_REPO_PATH = "C:\caminho\do\seu-app"
repromend serve

O daemon sobe em 127.0.0.1:8787 e agora mostra no terminal o endereço do painel: http://127.0.0.1:8787/ui. Antes, só o README dizia onde ficava. O Docker Desktop precisa estar aberto.