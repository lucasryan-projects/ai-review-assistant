# Gallup Again backend

FastAPI resolves a synthetic persona, checks its scope and serves employee overviews, record bundles, team engagement, assistant responses and Review Briefs. Repositories handle parameterized, read-only PostgreSQL access. Services own metrics and scope checks. The [Review Assistant guide](ai/REVIEW_ASSISTANT.md) describes the model and evidence boundary.

## Interfaces

The frontend sends `X-Demo-Employee-Id` after persona selection. `/demo/personas` lists available identities when enabled and `/demo/me` resolves the current actor. The Manager sees eligible Active and Leave direct reports. HR/Admin has company-wide employee access where the service grants it. The Employee persona cannot open the manager workspace.

- `GET /manager/reports` lists employees in authorized scope with cursor pagination.
- `GET /manager/reports/{employee_id}/overview` and `/record` return scoped employee summaries and records.
- `GET /manager/engagement` and `GET /manager/reports/{employee_id}/engagement` provide permitted group and survey results.
- `POST /manager/reports/{employee_id}/conversation` runs the Review Assistant. Review Brief actions use a separate browser workspace header. [Brief lifecycle](other/REVIEW_BRIEF.md)

The header is a synthetic persona selector. The API should run on loopback with synthetic data. A client's chosen employee ID never grants access.

## Health and startup

Use the [root installation and launch guide](../README.md#install-dependencies). Startup validates the database URL without opening a database connection. Malformed or absent configuration fails startup with a sanitized message.

| Probe | What it checks |
| --- | --- |
| `GET /health` | FastAPI process. |
| `GET /health/db` | Read-only `SELECT 1`. A 503 indicates a dependency failure. A 200 only establishes connectivity. |
| `POST /health/llm` | Configured conversation provider. Sends a fixed prompt with a 16-token limit and can incur a small charge. |

Database connections use a three-second connection timeout and two-second statement and lock timeouts. These do not bound total HTTP duration. The connection is released after each read.

## Checks

Run from the repository root.

```sh
env -u PYTHONPATH .venv/bin/python -m pytest -c backend/pytest.ini backend/tests -q
```

With an authorized populated database, the following checks use private backend settings. The workspace check verifies current record and role scope, source values and read-only transactions. The optional `--live-conversation` flag sends a question to the configured Azure deployment.

```sh
env -u PYTHONPATH .venv/bin/python -m pytest -c backend/pytest.ini backend/checks/test_live_database.py -q
PYTHONPATH=backend .venv/bin/python backend/scripts/check_workspace.py
```

## Saved insights

The application consumes saved insight artifacts from `backend/.insights/` when present. Missing artifacts surface as unavailable. Operators can inspect the available preparation commands with `PYTHONPATH=backend .venv/bin/python -m app.insights --help`.
