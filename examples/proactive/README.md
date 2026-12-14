# Modo proativo em Pull Requests (GitHub Actions)

Para rodar o ReproMend automaticamente a cada Pull Request, ative `proactive.enabled: true` nos agentes desejados do `agent-scope.yaml`, cadastre o segredo `LLM_API_KEY` nas configurações do repositório e crie `.github/workflows/repromend.yml`:

```yaml
name: ReproMend Proativo
on: [pull_request]
permissions: { contents: read, pull-requests: write }
jobs:
  proactive:
    uses: Boarreto/repromend/.github/workflows/repromend-proactive.yml@main
    with:
      model: gemini/gemini-3.5-flash
      python-version: "3.12"
    secrets:
      llm_api_key: ${{ secrets.LLM_API_KEY }}
```
