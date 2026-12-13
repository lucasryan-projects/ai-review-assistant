# Gallup Again frontend

React, TypeScript, and Vite provide the manager workspace, Review Assistant, Review Brief editor, Team Overview and AI Governance Center. See the [root setup guide](../README.md#install-dependencies) and [design system](../dev/demo_guidance/DESIGN_SYSTEM.md).

## Configuration

Run npm commands at the repository root. Vite reads public settings from `frontend/`. To override a default, copy [the example](../frontend/.env.example) to `frontend/.env.local` and restart Vite. Keep credentials in the private root backend configuration.

| Setting | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `/api` | Root-relative browser API prefix. Embedded in builds. |
| `BACKEND_PROXY_TARGET` | `http://127.0.0.1:8000` | Vite development proxy target. |
| `VITE_ENABLE_DEMO_LOGIN` | `true` | Show the walkthrough login before persona selection. Set false to open the persona picker directly. |

The browser sends requests through the API and uses the synthetic persona header for scoped reads. The login is a walkthrough screen. The backend resolves personas and enforces access.

## Workspace

- **Employees** opens the selected employee's Overview and Records & Documents. The browser renders PDFs from bounded, scoped records using jsPDF and [local Inter fonts](other/DOCUMENT_FONTS.md), with a readable text view when rendering is unavailable. Opening a document re-fetches the scoped record bundle.
- **Review Assistant** sends a question and the Q12 setting to the conversation route. Typed findings, limitations and available sources are rendered separately. Evidence can be collected into a [Review Brief](other/REVIEW_BRIEF.md).
- **Team Overview** shows group survey results, comparisons and available prepared takeaways.
- **AI Governance** displays a bundled Model Performance snapshot and About the Agent. AI Activity and Appeals & Feedback are previews of future workflows. The issue affordance opens the appeals preview.

## Checks

Run `npm test` for interaction tests, `npm run typecheck` for TypeScript, or `npm run build` for both type checking and a build. Vite writes the ordinary build to `frontend/dist/`. For a browser walkthrough on the local stack, use the [manager walkthrough](DEMO.md).
