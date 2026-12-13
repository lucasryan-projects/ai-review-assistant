# Data Generation

_Veridian Financial Group_

This utility generates and validates baseline synthetic corporate CSVs. See the
[database guide](DATABASE.md) for the relationship between these outputs
and the prepared application dataset.

## Setup and commands

Use the shared Python 3.11+ root environment. See the root
[optional dependency setup](../README.md#optional-datagen-dependencies).
The following usage commands run from the project root; generation is optional
and is not part of application installation or validation:

```sh
.venv/bin/python -m datagen.main
.venv/bin/python -m datagen.main --validate-only
.venv/bin/python -m datagen.main --datasets performance_reviews
.venv/bin/python -m datagen.main --datasets project_tasks --overwrite
.venv/bin/python -m datagen.main --output-dir /tmp/veridian-demo --company-size 120 --project-count 12
```

`python datagen/main.py` also works. `--help` lists datasets and options. A failed
check returns exit code 1; intentionally empty datasets return success.

Existing CSVs are reused and validated by default. `--overwrite` explicitly permits
replacement of requested datasets. Missing dependencies are generated; existing
dependencies are reused. Replacing a dataset also regenerates existing downstream
dependents, recursively, to avoid stale metrics. The five circular organizational
tables form one unit. Partially existing organizational layers require explicit
replacement. Reports are refreshed on each run; validation-only never writes CSVs.

For reproducibility, keep Python and dependency versions fixed. Exact versions are
recorded in `data/generation_summary.json`. Each generator and each latent employee
profile uses an independent seeded random stream, so selected generation matches
full generation with the same configuration. No network calls occur during generation.

## Configuration

[`datagen/config.py`](../datagen/config.py) centralizes dates, seed, company size, department weights and team names,
project/task volumes, training frequency, quarterly goal frequency, feedback volume,
promotion probability, team-size concentration, output path, overwrite policy, and
optional narrative policy. Lower team-size concentration increases size variation.
The default snapshot is September 30, 2026, retaining October 1, 2023 onward.
Observed events stop at the earlier of simulation end and reference date; deadlines
and certification expirations can extend beyond it. Hire and current-role dates
can predate the retention window because they describe the current workforce.

CLI flags override common settings. When reusing an output directory or validating,
the CLI restores its recorded configuration before applying flags. A changed
generation configuration requires a new output directory or full `--overwrite`.
For custom configurations, call `datagen.main.generate(Config(...))` in Python.
Company size must allow one executive, one director per department, and one manager
per team (59 employees for the default structure).

Optional free text stays null. `optional_text` is reserved for future enrichment
and currently defaults to false; enabling it does not create narratives. Short goal
labels and task titles are generated because they identify structured work.

## Order and relationships

1. Departments, locations, teams, positions, employees: build together to resolve
   department-head and team-lead references, then validate the complete layer.
2. Career history and email accounts.
3. Projects and tasks, followed by training and quarterly goals.
4. Quarterly performance reviews and peer feedback.
5. Narrative-only/incomplete datasets, engagement groups and assessment submissions.

Ten department headcounts follow the specified weights exactly at the default
2,500 employees. The specified 48 teams have variable sizes. Larger teams have two
managers. Individual contributors report to a manager on their own team; managers
report to their department director, and directors report to the CEO. Supervisors
are hired before their reports. Project leaders are managers or senior employees,
and tasks are assigned within their functional team, after hiring. Projects track
selected initiatives rather than every employee's routine activity, so task evidence
is intentionally sparse for some employees.

Unexported employee ability and team/employee pressure affect task outcomes and
hours, training completion, goals, review ratings, and peer feedback probabilistically.
Complexity affects estimates, rework, and assignment weights. Annual compliance
training is mandatory; other training reflects team function or leadership level.

## Conservative interpretations

- The specification mixes integer IDs and string foreign keys. IDs use canonical
  decimal representations in CSV; declared string fields are read as strings and
  integer fields as integers. Cross-table comparisons normalize their representation.
- Supporting departments/teams/email-account tables define column names without
  full type constraints. IDs are integers, head/lead values reference employees,
  and email addresses are unique. One account per employee is permitted by the
  documented non-strict 1:1 relationship. Addresses use the reserved `.example` domain.
- `supervisor_id` is NOT NULL even though a root executive has no supervisor. The
  single CEO references themselves as an explicit root sentinel. Other self-reporting
  relationships are invalid; CEO performance reviews are omitted.
- The workforce snapshot contains active employees and employees on leave. No
  termination dates exist in the master schema, so terminated employees and inferred
  historical absences are not invented. Earlier records cannot reconstruct leave.
- History retains every assignment overlapping the simulation window. An initial
  `Snapshot` begins at the window boundary when the role predates retention. Current
  assignments agree with the master. Promotions move an individual contributor up
  one level after at least 540 days; departments and locations remain stable.
- Reviews cover completed calendar quarters, require at least 30 days' tenure,
  and use the current supervisor (reporting lines remain stable). Tasks are attributed
  to their due-date quarter, falling back to creation date. Completion is counted only
  if completed by that quarter's end. Goals use the end-date quarter and completed
  status; the schema has no separate actual goal-completion date. Zero denominators
  produce null metrics. Overall rating is the component mean rounded to two decimals.
- Training statuses use `Not started`, `In progress`, `Completed`, `Withdrawn`, and
  `Expired`; the specification lists descriptions without a formal enum. Certifications
  require completed training and a passing score of 70, and expire after one year.
- Self-assessment rows represent quarterly submissions; all optional narrative fields
  remain null. They carry no claims about accomplishments or development needs.

## Intentionally unpopulated datasets

| Dataset | Reason |
| --- | --- |
| `recognition_logs` | No columns specified; zero-byte file. |
| `q12_questions` | Partial question reference; headers `id,text,element,engagement_need` only. |
| `q12_surveys`, `q12_results` | Deferred because the question reference is incomplete. |
| `manager_notes` | Core content is required narrative, deferred for later enrichment. |
| `email_records`, `email_recipients` | Required email bodies are deferred; recipients depend on emails. |

Company, department, and team engagement groups are populated independently.
Location groups are omitted because the group schema has no location key. No survey
responses, suppression thresholds, or authentic-looking external benchmarks are
invented. Aggregate validation checks score counts, weighted means, top-box values,
and nondisclosure of suppressed values if results are supplied in the future; survey
generation remains disabled until its reference specification is complete. HR filings
have neither a schema nor an output path and therefore have no invented file.

## Validation and reports

Every dependency layer is validated before its data is consumed. Unexpected failures
block affected generators, remain visible in the report, and return a failing exit
code; independent datasets can still finish. Validation checks CSV shape, keys,
required fields, types, categories, bounds, dates, reporting hierarchy, history
continuity/current assignments, project membership, certification rules, reporting
periods, and review metrics recomputed from source datasets.

`data/generation_summary.json` records configuration, dependency versions, actions
(`written`/`reused`), row counts, statuses, and reasons for empty datasets.
`data/validation_report.json` also reports missing-value percentages, numeric
min/mean/max, category frequencies, and every failed check. Null optional narratives
are reported as missing percentages and do not trigger warnings or failures.

Statuses are `generated`, `initialized_only`, and `failed`. A fully defined dataset
can also be empty when its configured volume is zero or no employees/periods qualify;
the report explains that outcome. Existing malformed CSVs are preserved unless
replacement was explicitly permitted and are reported as failures.
