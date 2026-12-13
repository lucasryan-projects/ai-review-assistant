# Gallup Again manager walkthrough

Gallup Again helps a manager prepare for a review conversation with a synthetic employee. The example below follows the same workflow a reviewer can inspect in the source. To run it, follow [installation and configuration](../README.md#install-dependencies) and connect to an authorized, populated synthetic database.

## Manager workflow

1. Open the app and select the **Manager** persona. The default catalog uses Manager 60, Employee 69 and HR/Admin 1. Only active personas found in the database appear. The sign-in screen is for demonstration.
2. Select a report from **Employees**. The **Overview** shows review history, competency indicators and task, training and goal coverage. The direct report list includes current Active and Leave reports and uses a paginated query.
3. Open **Records & Documents** to browse records and inspect a rendered source document. Use the underlying records to check dates, status and context.
4. Open **Review Assistant** with **Ask about** the selected employee. Select a prepared starter if available or ask a question about the selected employee, for example “Summarize the recorded training and goal progress.” A configured Azure deployment is required for the integrated assistant. Inspect cited records and coverage gaps before collecting evidence.
5. Save a supported evidence item, open the **Review Brief**, and review the overview and collected items. Edit the brief, approve it and export DOCX or PDF. Keep the review workspace open until you have downloaded what you need. [Review Brief workflow](other/REVIEW_BRIEF.md)
6. Open **Team Overview** to inspect authorized survey waves and group-level engagement. Filter by survey and group where available. Prepared takeaways may be unavailable if the operator has not generated them.

With HR/Admin selected, the Employees view can browse the company-wide list. The Employee persona shows an identity and role landing page. Company Overview, employee transparency, AI Activity and appeals are work in progress. The Governance Center includes a model card and reviewed benchmark snapshot.

## Presentation mode

Run `./scripts/start-pres.sh` and wait for the readiness screen. It warms selected resources from [the manifest](../scripts/presentation.json) and reports missing items, such as saved conversation starters. Edit manifest IDs to match the authorized dataset. Each `team_waves` entry contains a group ID and survey ID.

Select **Enter Gallup Again** to begin or **Retry warm-up** after resolving a setup issue. To refresh cached reads after an external update, reload the page and retry warm-up. Reloading ends the current browser review workspace. API authorization still applies to cached reads and routes beyond the warm-up selection. Readiness initializes model transport. The first chat turn contacts the configured deployment.

## Verification

Use **Connection status** to inspect API, database and model availability. The [workspace smoke check](BACKEND.md#checks) verifies scoped database reads, and `--live-conversation` adds one live question. For an extended synthetic case with annotated source material, see the [Jessica Garza case](../dev/demo_guidance/jessica-garza/README.md).
