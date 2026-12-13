# Gallup Again Review Assistant

The integrated Review Assistant prepares an evidence-based answer about one selected employee. The workspace calls `POST /manager/reports/{employee_id}/conversation` with a question of up to 1,000 characters and an optional `q12_context` boolean. Enable it with `DEMO_IDENTITY_ENABLED=true` and `ORCHESTRATION_BETA=true`. The service uses Azure OpenAI's v1 Responses endpoint. Set `GW_AZURE_OPENAI_KEY`, `GW_AZURE_OPENAI_MODEL` and `GW_AZURE_ENDPOINT` in the private backend environment. Supply the Azure deployment name and HTTPS resource root. Explicit process settings override the root dotenv. [Setup](../../README.md#private-backend-configuration)

## Evidence and scope

The backend resolves the actor, selected employee, data categories and permitted survey groups before proposing actions to the model. Each turn receives only the available tool choices, permitted selectors and bounded results. Dispatch and delivery recheck scope and citation membership. Retrieved text is untrusted evidence. The model receives the question, selected evidence and relevant guidance, and the server computes metrics from recorded values.

| Tool | Evidence |
| --- | --- |
| `task_evidence` | A bounded slice of recent task rows from fixed, parameterized SQL. |
| `text_sql` | A nested model request proposes typed filters and ordering for task records. The server validates them, adds the authorized scope, compiles SQL and binds parameters. |
| `evidence_search` | Bounded lexical search of allowed review, self-assessment, feedback and manager-note passages, with field and character locations. |
| `employee_analytics` | Recorded all-time task, goal and training completion with denominators and source samples. |
| `review_comparison` | Recorded subject and same-team peer rating comparisons for a selected competency and period. |
| `q12_results` | Discovers eligible group and survey selectors, retrieves recorded results or compares two waves for the same group and item. |

The controller supports up to seven turns, six dispatches and nine shared model calls, including nested requests, within a 90-second cooperative deadline. Each controller call is bounded to 128 KiB of measured prompt and schema input and 2,400 output tokens. Each request starts with fresh capabilities and evidence. The service maintains no server chat history.

## Q12 interpretation

Q12 is group-level evidence. Discovery identifies eligible selectors; numeric claims require retrieved or compared results. With `q12_context` enabled, the controller can request relevant interpretation for actual authorized results. The [curated knowledge release](Q12_KNOWLEDGE.md) supplies item meanings and interpretation limits. Guidance references identify that release and are separate from citations to corporate records. Suppressed and missing values remain explicit. The switch applies to a conversation request and the integrated path defaults it to true.

## Response and limitations

The response uses schema `orchestration.v1`, with `mode: "alpha"` as the rendering discriminator and `assistant_generation: "beta"` and `orchestrator_version: "v2"` as implementation metadata. The client renders typed records, passages, metrics, citations and limits. Supported evidence remains visible when another lookup has partial coverage or fails. An unsupported request can return limitations without evidence. Dependency failures can return a sanitized 503.

An active Review Brief can receive eligible evidence candidates and anchors from the same response. See the [Brief lifecycle](../other/REVIEW_BRIEF.md).

## Local diagnostics and activity files

`DEMO_DIAGNOSTICS=true` emits request-correlated metadata to the backend logger. `SAVE_AGENT_LOGS=true` separately records integrated-assistant activity in daily UTC JSONL files in `backend/app/ai/logs/`. The latter can contain questions, answers and operational metadata. Restart the backend after changing either setting. Keep these files private and manage retention manually. The Governance Center does not consume them.

For local analysis, run `.venv/bin/python backend/scripts/activity/get_token_usage.py` from the checkout. It reads the local activity files and writes an ignored `token_usage.csv` beside the exporter and its analysis notebook. Treat the export as an operational artifact.

## Checks and SQL inspection

Run the [backend fixture suite](../BACKEND.md#checks) without configured private services. The documented workspace smoke check has separate read-only database and opt-in Azure paths. The [evaluation guide](evaluation/EVALUATION.md) covers optional corpus runs and reviewed aggregates.

The SQL inspection CLI calls the same Text-to-SQL node as the Review Assistant. It uses a live Azure request and an authorized database read. If the subject is omitted, it selects an eligible direct report with tasks from the synthetic Manager persona. The terminal shows the validated proposal, compiled SQL, bound parameters and retrieval counts.

```sh
PYTHONPATH=backend .venv/bin/python -m app.ai.inspect_text_sql --question "Show recorded suspended tasks."
```

## Compatibility paths

The existing `ORCHESTRATION_ALPHA` alias remains accepted. Process values take precedence over dotenv values. The Beta spelling wins when both appear in the same source.

With the integrated path disabled, `/conversation` uses the compatibility assistant. `ASSISTANT_MODE=simulated` returns an explicit unavailable response there. `ASSISTANT_MODE=openai` uses the optional legacy OpenAI adapter if a server-only `OPENAI_API_KEY` is configured. `OPENAI_MODEL` defaults to `gpt-4.1-mini` for this adapter. The older `/chat` endpoint still accepts its limited dashboard starter questions and can produce labeled simulation over real retrieved records. The current manager UI uses `/conversation`.
