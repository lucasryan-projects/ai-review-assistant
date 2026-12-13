# AI Performance Review Assistant
*Gallup Again — Fall 2026 Business Analytics Case Competition*

---

**Gallup Again** is an AI-powered employee performance and engagement platform designed to assist managers in leading informed and impactful performance reviews.

The platform explores how artificial intelligence can support more informed, evidence-based performance conversations by bringing fragmented employee records, operational metrics, and engagement data into a unified managerial workspace.

Built around a synthetic financial services organization, Veridian Financial Group, the system combines relational data management, quantitative analytics, and orchestrated large language model capabilities to help managers prepare for performance reviews while preserving human judgment and accountability.

Originally developed for the Fall 2026 Business Analytics Case Competition, this repository serves as the public technical release of the project.

(c) Lucas Ryan, Kevin Etesham, Selena Owen and Surafel Debebe 2026, [APACHE 2.0](LICENSE)

- [Manager walkthrough](docs/DEMO.md)
- [Review Brief workflow](docs/other/REVIEW_BRIEF.md)
- [Local setup](#install-dependencies)

### Application Preview

<details>
    <summary> Screenshots from a live demonstration on the synthetic "Viridian Financial Group" data </summary>


**Employee Overview – Manager Dashboard**

<img src="assets/employee-overview.png" alt="employee-overview" width="800">

**AI-assisted Performance Review Brief**

<img src="assets/review-brief.png" alt="review-brief" width="800">


**Team Overview – Q12 Engagement Dashboard**

<img src="assets/engagement-dashboard.png" alt="engagement-dashboard" width="800">

</details>

---

## Overview

### Key Features

- **AI Review Assistant** — An orchestrated LLM system that retrieves, analyzes, and synthesizes employee information with traceable source references.
- **Employee Performance Analytics** — Historical performance evaluations, competency trends, goal outcomes, and operational metrics.
- **Team Engagement Analytics** — Interactive analysis of employee engagement, including question-level insights, historical trends, and organizational benchmarks.
- **Evidence-Based Review Briefs** — A manager-led workspace for assembling supporting evidence and exporting structured performance review documents.
- **Contextual AI Insights** — Pre-generated, employee- and team-specific insights that surface relevant information throughout the application.
- **AI Governance & Evaluation** — Documented model behavior, offline benchmarking, evidence validation, and prototype safeguards.
- **Synthetic Enterprise Database** — A relational organizational data model supported by a configurable synthetic data generation pipeline.

### Architecture

The React and TypeScript frontend accesses FastAPI through a same-origin API path. Backend repositories read PostgreSQL in read-only transactions. Services enforce report and engagement scope and compute metrics. The Review Assistant uses Azure OpenAI to choose bounded retrieval and analytics tools, then validates the answer's source references before returning it. Review Briefs collect approved evidence for DOCX or PDF export and are held in memory within a browser review workspace.

### Component guides

- [Frontend configuration and workspace](docs/FRONTEND.md)
- [Backend interfaces and checks](docs/BACKEND.md)
- [PostgreSQL schema and operator scripts](docs/DATABASE.md)
- [Synthetic data generator](docs/DATAGEN.md)
- [Review Assistant and evidence flow](docs/ai/REVIEW_ASSISTANT.md)
- [Offline evaluation and benchmark review](docs/ai/evaluation/EVALUATION.md)

<details>
<summary>Full setup guide</summary>

## Setup Guide

### Install dependencies

Run commands from the repository root. Use Python 3.11+, Node 24.19+ within 24.x, and npm 11.17+ within 11.x. If you use nvm, `nvm install` and `nvm use` select the version in `.nvmrc`. The launch scripts target macOS Bash 3.2 and use standard shell tools, including `curl` and `lsof`.

```sh
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
npm ci
```

For runtime-only Python dependencies, install `requirements.txt` instead of `requirements-dev.txt`. Both Python dependency groups use the shared root environment. npm installs at the root. A leftover `frontend/node_modules/` from an older checkout can shadow dependencies. Move it aside before testing the root installation if present.

#### Optional datagen dependencies

```sh
.venv/bin/python -m pip install -r requirements-datagen.txt
```

The [generator guide](docs/DATAGEN.md) describes supported outputs and gaps. Database provisioning is separate from application startup.

### Private backend configuration

Create `.env` from [the example](.env.example) if it does not exist. Set the connection and model values privately. Explicit process settings take precedence over the root file. The backend treats dotenv values literally and resolves the file relative to the checkout.

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | Authorized PostgreSQL URL, with credentials percent-encoded and optional `sslmode`. Supply the reachable host or established tunnel and database name. |
| `DEMO_IDENTITY_ENABLED` | Set to `true` to use the synthetic persona catalog. Personas are impersonable, so use only on loopback with synthetic data. |
| `ORCHESTRATION_BETA` | Set to `true` for the integrated Review Assistant. With the integrated path disabled, the workspace uses its compatibility assistant. |
| `GW_AZURE_OPENAI_KEY`, `GW_AZURE_OPENAI_MODEL`, `GW_AZURE_ENDPOINT` | Server-only Azure key, deployment name, and HTTPS resource root for the integrated assistant. |
| `DEMO_DIAGNOSTICS`, `SAVE_AGENT_LOGS` | Optional local diagnostics and activity capture. Both default off. [Logging and retention](docs/ai/REVIEW_ASSISTANT.md#local-diagnostics-and-activity-files) |

The compatibility assistant defaults to `ASSISTANT_MODE=simulated`. In that mode the workspace conversation reports that the assistant is unavailable. The older dashboard chat still supports labeled, limited simulation. See the [assistant guide](docs/ai/REVIEW_ASSISTANT.md#compatibility-paths) for the existing OpenAI opt-in.

### Launch

```sh
./scripts/start.sh
```

Open <http://127.0.0.1:5173> if the browser does not open automatically. Select a Manager persona and a report, then open **Review Assistant**. The launcher waits for both HTTP servers and exits if port 8000 or 5173 is occupied. Use `--no-browser` to skip opening the browser. Ctrl+C stops the processes started by the launcher.

The same servers can be started in separate terminals.

```sh
env -u PYTHONPATH .venv/bin/python -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```

```sh
npm run dev
```

Vite proxies `/api` to the backend. If you change the backend port, see the [frontend configuration](docs/FRONTEND.md#configuration). A production deployment would need its own routing and access controls.

#### Launch in "presentation mode"

```sh
./scripts/start-pres.sh
```

The launcher builds a temporary frontend and serves it with the API on <http://127.0.0.1:5174>. It enables demo personas and defaults to the integrated assistant. The readiness screen warms selected scoped reads, frontend document assets and the bundled benchmark. Chat makes live requests after entry. Use `--no-browser`, `PRESENTATION_PORT`, or `PRESENTATION_MANIFEST` as needed. The [presentation manifest](scripts/presentation.json) uses IDs from the prepared dataset. [Readiness and retry behavior](docs/DEMO.md#presentation-mode)

### Checks

```sh
env -u PYTHONPATH .venv/bin/python -m pytest -c backend/pytest.ini backend/tests -q
npm test
npm run build
.venv/bin/python -m pip check
```

The test suites use fixtures. `GET /health` checks the API process, `GET /health/db` checks a read-only database connection, and the **Connection status** model probe checks the configured model with a fixed prompt. For record coverage and scope checks against an authorized database, see the [backend checks](docs/BACKEND.md#checks).

</details>

---

## Prototype limits

Synthetic persona selection provides no production authentication. Briefs expire with the review workspace, and chat has no server-side conversation history. Saved agenda panels, starter questions and team insights require prepared local artifacts. Employee transparency, Company Overview, AI Activity and appeals are work in progress. Governance shows a bundled benchmark snapshot and a model card. Treat model answers as preparation material and verify their evidence before using them.

---

## Acknlowledgements

This project was developed as part of the Fall 2026 Business Analytics Case Competition at the George Washington University School of Business.

We extend our appreciation to:

- **The George Washington University School of Business** for providing the academic foundation and opportunity to develop this project.
- **Patrick Hall** for their guidance, instruction, and support throughout the development process.
- **Gallup** for inspiring the project's approach to employee engagement and performance development through its research and methodologies.
- **The competition judges and industry professionals** for their time, feedback, and valuable perspectives on the project's development and potential applications.

This project is an independently developed educational prototype and is not an official Gallup product. It does not imply endorsement by Gallup or the George Washington University.

### Project Team

Gallup Again was developed by a team of undergraduate and graduate Business Analytics students at the 
George Washington University School of Business for the Fall 2026 Business Analytics Case Competition.

- [Lucas Ryan](https://www.linkedin.com/in/lucasryan360/), B.S. in Business Analytics (Expected May 2027)
- [Kevin Etesham](https://www.linkedin.com/in/kevinete/), B.S. in Business Analytics (Expected December 2026)
- [Selena Owen](https://www.linkedin.com/in/selena-owen/), M.S. in Business Analytics  (Expected May 2027)
- [Surafel Debebe](https://www.linkedin.com/in/surafel-debebe/), M.S. in Business Analytics  (Expected December 2026)

### Licensing & Intellectual Property

This project is licensed under the [Apache License 2.0](LICENSE).
Original source code and documentation may be used, modified, and
distributed in accordance with the terms of this license.

Gallup Again was independently developed as an educational project
for the Fall 2026 Business Analytics Case Competition at [The George
Washington University School of Business](https://business.gwu.edu/).

This project is not an official product of, affiliated with, or
endorsed by [Gallup](https://gallup.com/) or the George Washington University.

Gallup's Q12® framework, associated research, trademarks, and
proprietary materials remain the intellectual property of their
respective owners. Third-party intellectual property, including
institutional branding, is not covered by this project's license.

All employee and organizational records associated with Veridian
Financial Group are synthetic and intended solely for demonstration,
research, and educational purposes.

---

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![React](https://img.shields.io/badge/React-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Azure OpenAI](https://img.shields.io/badge/Azure_OpenAI-0078D4?logo=openai&logoColor=white)](https://azure.microsoft.com/en-us/products/ai-services/openai-service)
[![License](https://img.shields.io/badge/License-Apache_2.0-lightgrey)](LICENSE)

---