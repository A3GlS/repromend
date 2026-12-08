# Roadmap Etapa 3 (v0.5.0) — Adaptadores Nativos de Observabilidade

## 1. Objetivo
Permitir que qualquer equipe adote o **CodeGuard Agent** sem precisar instalar o middleware próprio — plugando diretamente na stack de telemetria que já roda em produção ou staging (OpenTelemetry, Sentry, Grafana/Loki e logs JSON estruturados).

---

## 2. Pré-requisitos
- Schema `ErrorEvent` estabilizado como contrato canônico interno.

---

## 3. Escopo Técnico e Arquitetura

### Camada de adaptadores (`src/codeguard/daemon/ingest/`)
- `base.py`: protocolo `TelemetryAdapter` que converte qualquer payload externo em `ErrorEvent` + aplica `redact_value` e `build_fingerprint` antes de entrar no pipeline.
- `otel_adapter.py`: receptor OTLP/HTTP (`POST /v1/traces` e `POST /v1/logs`) que filtra spans com `status.code == ERROR` e extrai `exception.type`, `exception.message`, `exception.stacktrace` e atributos HTTP.
- `sentry_adapter.py`: receptor de webhooks do Sentry (SaaS ou self-hosted) com validação de assinatura `Sentry-Hook-Signature`.
- `loki_adapter.py`: receptor de alertas do Grafana Alerting / Loki com extração de stack trace de logs estruturados.
- `generic_json_adapter.py`: mapeamento declarativo via JSONPath para times com pipelines próprios (Fluent Bit, Vector, Logstash).

---

## 4. Plano de Entregas (Checklist)

- [ ] **3.1 Refatoração da Ingestão:** Criar roteador `/ingest/{adapter_name}` desacoplado do `/events` nativo.
- [ ] **3.2 Adaptador OpenTelemetry (OTLP):** Suportar exceções vindas de spans e logs OTel sem exigir SDK proprietário.
- [ ] **3.3 Adaptador Sentry Webhook:** Transformar eventos `issue.created` / `error.created` do Sentry self-hosted em `ErrorEvent` e opcionalmente comentar o link do PR de volta na Issue do Sentry.
- [ ] **3.4 Adaptador Grafana/Loki & JSON Genérico:** Suportar regras de extração configuráveis em `agent-scope.yaml`.
- [ ] **3.5 Sanitização defensiva na entrada do Daemon:** Garantir dupla camada de redação PII no servidor (mesmo quando a fonte externa não sanitizou o log).

---

## 5. Riscos e Mitigações
- **Eventos sem `commit_sha` (release tag):** Permitir fallback para resolução de tag/release do Git ou branch configurada, sinalizando baixa confiança no PR caso o código atual difira do stack trace.
- **Alto volume de traces OTel:** Filtrar exclusivamente eventos com exceção registrada antes de deserializar payloads pesados.

---

## 6. Critérios de Pronto (Definition of Done)
- [ ] Um erro gerado em uma app instrumentada apenas com OpenTelemetry dispara a reprodução na sandbox e abre PR normalmente.
- [ ] Suíte de testes com fixtures reais de payloads OTel, Sentry e Grafana/Loki validando conversão e redação de PII.
