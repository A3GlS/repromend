# Padrões de bug que o agente confere

Alguns erros se repetem em qualquer backend: ler antes de travar, guarda que não cobre todos os caminhos, falha silenciosa, teste que depende do vizinho. Este documento diz como o ReproMend usa esses padrões em três lugares:

- no próprio código;
- no checklist que todo agente recebe;
- nas regras que cada projeto passa ao seu agente.

A lição que mais pesa: **regra escrita não basta.** Regra que só está num documento acaba quebrada. O que segura de verdade é um teste-guarda. Por isso cada conserto abaixo tem um teste que falhava antes, em `tests/test_known_bug_patterns.py`.

## 1. Os mesmos padrões no código do ReproMend

| Padrão | O que estava errado | Conserto |
|---|---|---|
| Guarda que não cobre todos os caminhos | O `fnmatch` aceita `..` dentro de `**`. Um evento com `culprit_file` igual a `app/estoque/../../../../segredo.txt` casava com o agente, e o arquivo do host ia para o prompt e para o painel. | `is_safe_repo_path` recusa `..`, caminho absoluto e unidade. `build_scope_context` só lê o que, resolvido, fica dentro do repositório. |
| Ler antes de travar | A rota conferia `has_event` e depois gravava. Dois POSTs com o mesmo `event_id` passavam os dois e o segundo sobrescrevia o primeiro. | `save_event` cria o arquivo em modo exclusivo (`"x"`). Quem perde a corrida recebe 409. |
| Um `try` cobrindo duas coisas | Uma falha do GitHub ao abrir o PR derrubava o ciclo inteiro, e a correção já validada na sandbox se perdia. | `_open_pr` guarda o rascunho do PR e diz na linha do tempo por que o PR não abriu. |
| Espera sem limite | A chamada ao modelo não tinha limite de tempo. Um provedor travado segurava para sempre a vaga da fila de ciclos. | A chamada tem timeout (`REPROMEND_LLM_TIMEOUT_SECONDS`, padrão 300). |
| Documentação que não bate com o código | O README mandava rodar `repromend validate-config agent-scope.yaml`, que o comando recusa. | O README passou a usar `--path`. |

Padrões conferidos sem achar defeito:

- **Corpo de requisição sem limite:** já é recusado acima de `MAX_EVENT_BYTES`.
- **`catch {}` que engole o 401:** o painel trata o 401 e pede o token.
- **Utilitário de proteção sem chamador:** nenhum.
- **Escrita em `os.environ` fora do lugar:** nenhuma.
- **Laço que aborta inteiro por causa de um item:** o resume já pula o evento ilegível.
- **Rota nova sem guarda:** `tests/test_auth.py` cobre todas as rotas protegidas.

## 2. O checklist que todo agente recebe

O prompt de todo agente traz estes itens sem que seja preciso configurar nada. O texto exato está em `PATCH_CHECKLIST` e `REPRO_CHECKLIST`, em `src/repromend/daemon/orchestrator/loop.py`.

Para o patch:

| Item | Por quê |
|---|---|
| Não esconder o erro com valor padrão, `except` vazio ou retorno vazio | A falha mais cara é a silenciosa: grava dado errado e ninguém vê. |
| Não criar fallback que mostra dado de outra entidade | Um conserto apressado vira o bug seguinte. |
| Trava antes da primeira leitura | Duas transações que leem antes de travar decidem com base num estado que já mudou. |
| A mesma guarda das funções irmãs | A guarda escrita em cada função falta justamente na função nova. |
| Guarda de divisão por zero | Some fácil numa refatoração. |
| Filtrar na consulta, não depois do LIMIT | Linhas que o filtro descartaria ocupam o limite, e os resultados certos somem. |
| Configuração pelo objeto de configurações | Duas fontes (processo e `.env`) dão respostas diferentes. |
| Revisar o conserto como código novo | Conserto também introduz bug. |

Para o teste de reprodução:

| Item | Por quê |
|---|---|
| Criar no próprio teste os dados de que ele precisa, sem depender de ordem, `.env` ou relógio | Teste que depende do vizinho passa sozinho e falha na suíte. |
| Nada de `if` escolhendo entre dois resultados | Teste de dois caminhos esconde o defeito. |
| Nada de mock com combinação que o código real não produz | Mock impossível faz passar uma tela ou função errada. |

## 3. Regras por projeto: `guidance`

O que é de cada projeto vai no campo `guidance` do agente, no `agent-scope.yaml`. Cabem ali nomes de função, regras de arquitetura e convenções. As que mais valem são as que já foram quebradas uma vez.

- **Limites:** até 30 regras, cada uma com até 400 caracteres.
- **Onde aparecem:** no prompt do teste e no do patch, como regras de quem mantém o repositório. O `agent-scope.yaml` é do operador do daemon, por isso essas regras não vão marcadas como `DADO_EXTERNO`.

Exemplo para um módulo de estoque:

```yaml
    guidance:
      - "Quem lê o saldo e depois grava o movimento trava o produto (SELECT ... FOR UPDATE) antes de ler."
      - "POST que só insere exige chave de idempotência; o mesmo id com outro corpo é 409."
      - "Filtre no SQL. Nada de LIMIT seguido de filtro em Python, nem consulta dentro de laço."
      - "Período: converta os limites para UTC uma vez; nada de (coluna AT TIME ZONE :tz)::date no WHERE."
      - "Texto em planilha sempre como texto: valor começando com = vira fórmula."
      - "Biblioteca síncrona (openpyxl, ReportLab, Pillow) dentro de async def só via to_thread."
      - "Configuração e ambiente pelo objeto de configurações, nunca os.getenv."
```

## 4. O que fica fora do alcance do agente

- **Front:** o agente corrige código Python a partir de uma exceção. Hidratação, contraste e tempo real na tela não geram exceção no servidor.
- **Regra de negócio mal entendida:** o teste de reprodução nasce da mesma leitura da regra que o código. O agente pega a exceção, não a regra errada que não levanta erro.
- **Verificações sobre o diff:** "trava depois do SELECT", "rota sem guarda" e "`LIMIT` seguido de filtro" são revisão estática de PR. É outro modo de trabalhar, que roda antes do merge e não depois do erro. Fica como candidato no roadmap.
