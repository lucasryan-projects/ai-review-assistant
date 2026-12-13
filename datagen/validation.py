import csv
import numpy as np
import pandas as pd

from .config import LEVELS
from .schema import SCHEMAS
from .utils import completion_metrics, read_dataset


def canonical(series):
    return series.astype("string")


def validate_dataset(config, name):
    schema = SCHEMAS[name]
    report = dict(status="failed", row_count=0, missing_pct={}, distributions={}, failed_checks=[])
    errors = report["failed_checks"]

    def check(condition, message):
        if not bool(condition):
            errors.append(message)

    try:
        path = config.output_dir / schema.path
        if schema.columns:
            with path.open(newline="", encoding="utf-8") as handle:
                reader = csv.reader(handle)
                check(next(reader, []) == schema.columns, "Column names/order do not match specification")
                for line, row in enumerate(reader, 2):
                    report["row_count"] += 1
                    if len(row) != len(schema.columns) and len(errors) < 20:
                        errors.append(f"CSV row {line}: expected {len(schema.columns)} fields, found {len(row)}")
        frame = read_dataset(config, name)
        report["row_count"] = len(frame)
        if schema.reason:
            report["reason"] = schema.reason
        report["missing_pct"] = {column: round(float(value), 2) for column, value in (frame.isna().mean() * 100).fillna(0).items()}
        if schema.key:
            check(not frame.duplicated(list(schema.key)).any(), f"Duplicate primary key {schema.key}")
        for column in schema.required:
            check(frame[column].notna().all(), f"{column}: required values missing")
            if schema.types[column] == "str":
                check(frame[column].dropna().str.strip().ne("").all(), f"{column}: required text is blank")
        for column, kind in schema.types.items():
            values = frame[column].dropna()
            if kind == "date" and len(values):
                check((values >= pd.Timestamp(config.simulation_start)).all() if column != "hire_date" and not (name == "employees" and column == "role_start_date") else True, f"{column}: before retained simulation window")
                if column not in ("target_end_date", "due_date", "end_date", "certification_expiry", "follow_up_date"):
                    check((values <= pd.Timestamp(config.cutoff)).all(), f"{column}: after simulation cutoff")
            if kind in ("int", "float") and len(values):
                check(np.isfinite(values.astype(float)).all(), f"{column}: non-finite numeric values")
                report["distributions"][column] = dict(min=float(values.min()), mean=round(float(values.mean()), 3), max=float(values.max()))
        for column, choices in schema.categories.items():
            check(frame[column].dropna().isin(choices).all(), f"{column}: invalid category")
            report["distributions"][column] = {str(value): int(count) for value, count in frame[column].value_counts().items()}
        for column, (lower, upper) in schema.bounds.items():
            values = frame[column].dropna()
            check((values >= lower).all(), f"{column}: below {lower}")
            if upper is not None:
                check((values <= upper).all(), f"{column}: above {upper}")
        if frame.empty:
            report["status"] = "initialized_only" if not errors else "failed"
            report.setdefault("reason", "No eligible records for the configured dates or volume.")
            return report
        references = {}

        def reference(dataset):
            if dataset not in references:
                references[dataset] = frame if dataset == name else read_dataset(config, dataset)
            return references[dataset]

        for column, (target, target_column) in schema.foreign.items():
            values = canonical(frame[column].dropna())
            if len(values):
                check(values.isin(canonical(reference(target)[target_column])).all(), f"{column}: foreign key to {target}.{target_column} missing")

        def ordered(first, second, label=None):
            mask = frame[first].notna() & frame[second].notna()
            check((frame.loc[mask, first] <= frame.loc[mask, second]).all(), label or f"{first} must be <= {second}")

        def hired_before(employee_column, date_column):
            employee_dates = reference("employees").set_index("employee_id")["hire_date"]
            hire = frame[employee_column].map(employee_dates)
            mask = frame[employee_column].notna() & frame[date_column].notna()
            check((frame.loc[mask, date_column] >= hire[mask]).all(), f"{employee_column}: {date_column} precedes hire")

        if name == "departments":
            heads = frame.department_head.map(reference("employees").set_index("employee_id").department_id)
            check((canonical(heads) == canonical(frame.department_id)).all(), "Department head belongs to another department")
            ranks = frame.department_head.map(reference("employees").set_index("employee_id").seniority_level)
            check(ranks.isin(["Director", "Executive"]).all(), "Department head must be Director or Executive")
        elif name == "teams":
            leaders = reference("employees").set_index("employee_id")
            check((canonical(frame.team_lead.map(leaders.team_id)) == canonical(frame.team_id)).all(), "Team lead belongs to another team")
            check(frame.team_lead.map(leaders.seniority_level).isin(["Manager", "Director", "Executive"]).all(), "Team lead must hold a management role")
            check((canonical(frame.team_lead.map(leaders.department_id)) == canonical(frame.department_id)).all(), "Team lead belongs to another department")
        elif name == "positions":
            names = frame.department_id.astype(int).map(reference("departments").set_index("department_id").department_name)
            check((names == frame.department_name).all(), "Position department_name does not match department")
        elif name == "employees":
            ordered("hire_date", "role_start_date")
            positions = reference("positions").set_index("position_id")
            teams = reference("teams").set_index("team_id")
            indexed = frame.set_index("employee_id")
            check((canonical(frame.position_id.map(positions.department_id)) == canonical(frame.department_id)).all(), "Position and employee departments disagree")
            check((frame.position_id.map(positions.seniority_level) == frame.seniority_level).all(), "Position and employee seniority disagree")
            check((canonical(frame.team_id.astype(int).map(teams.department_id)) == canonical(frame.department_id)).all(), "Team and employee departments disagree")
            supervisor_level = frame.supervisor_id.map(indexed.seniority_level)
            root = frame.employee_id == frame.supervisor_id
            check(int(root.sum()) == 1 and frame.loc[root, "seniority_level"].eq("Executive").all(), "Exactly one Executive must be the self-referencing root")
            ranks = frame.seniority_level.map({level: index for index, level in enumerate(LEVELS)})
            supervisor_ranks = supervisor_level.map({level: index for index, level in enumerate(LEVELS)})
            check((supervisor_ranks[~root] > ranks[~root]).all(), "Supervisor must outrank employee")
            check((frame.supervisor_id.map(indexed.hire_date) <= frame.hire_date).all(), "Supervisor hired after direct report")
            individual = frame.seniority_level.isin(LEVELS[:3])
            check((canonical(frame.loc[individual, "supervisor_id"].map(indexed.team_id)) == canonical(frame.loc[individual, "team_id"])).all(), "Individual contributor reports outside their team")
            check(supervisor_level[individual].eq("Manager").all(), "Individual contributor needs a team manager")
            manager = frame.seniority_level.eq("Manager")
            check((canonical(frame.loc[manager, "supervisor_id"].map(indexed.department_id)) == canonical(frame.loc[manager, "department_id"])).all(), "Manager reports outside department")
        elif name == "employee_history":
            ordered("start_date", "end_date")
            check((frame.end_date.dropna() <= pd.Timestamp(config.cutoff)).all(), "History end date is in the future")
            hired_before("employee_id", "start_date")
            check((frame.is_current == frame.end_date.isna()).all(), "Current history must have null end_date; past history must have end_date")
            employees = reference("employees").set_index("employee_id")
            current = frame[frame.is_current].set_index("employee_id")
            check(not current.index.duplicated().any() and set(current.index) == set(employees.index), "Exactly one current history assignment required per employee")
            for column in ("position_id", "department_id", "location_id"):
                expected = current.index.to_series().map(employees[column])
                check((canonical(current[column]) == canonical(expected)).all(), f"Current history {column} disagrees with employee")
            expected_start = current.index.to_series().map(employees.role_start_date).clip(lower=pd.Timestamp(config.simulation_start))
            check((current.start_date == expected_start).all(), "Current history start differs from retained role start")
            ordered_history = frame.sort_values(["employee_id", "start_date"])
            previous_end = ordered_history.groupby("employee_id").end_date.shift()
            has_previous = previous_end.notna()
            check((ordered_history.loc[has_previous, "start_date"] == previous_end[has_previous] + pd.Timedelta(days=1)).all(), "History assignments overlap or contain gaps")
            first = ordered_history.groupby("employee_id").first()
            expected_first = first.index.to_series().map(employees.hire_date).clip(lower=pd.Timestamp(config.simulation_start))
            check((first.start_date == expected_first).all(), "History must cover employment within retained window")
            positions = reference("positions").set_index("position_id")
            check((canonical(frame.position_id.map(positions.department_id)) == canonical(frame.department_id)).all(), "History position and department disagree")
            promoted = current.change_reason == "Promotion"
            hires = current.index.to_series().map(employees.hire_date)
            check(((current.loc[promoted, "start_date"] - hires[promoted]).dt.days >= 540).all(), "Promotion before 540 days of employment")
        elif name == "projects":
            ordered("start_date", "target_end_date")
            ordered("start_date", "actual_end_date")
            hired_before("supervisor_id", "start_date")
            check((frame.status.eq("Complete") == frame.actual_end_date.notna()).all(), "Complete projects require actual_end_date; others must leave it null")
            levels = frame.supervisor_id.map(reference("employees").set_index("employee_id").seniority_level)
            check(levels.isin(LEVELS[2:]).all(), "Project supervisor must be Senior or above")
            roles = frame.supervisor_id.map(reference("employees").set_index("employee_id").role_start_date)
            check((frame.start_date >= roles).all(), "Project leader had not yet entered their supervisory role")
        elif name == "project_tasks":
            for first, second in (("created_date", "start_date"), ("created_date", "due_date"), ("start_date", "complete_date")):
                ordered(first, second)
            hired_before("employee_id", "created_date")
            check((frame.task_status.eq("Complete") == frame.complete_date.notna()).all(), "Task completion date/status disagree")
            check(frame.loc[frame.task_status == "Complete", "start_date"].notna().all(), "Completed task must have start_date")
            check(frame.loc[frame.task_status == "Not Started", "start_date"].isna().all(), "Unstarted task has start_date")
            check(frame.loc[frame.task_status == "Not Started", "actual_hours"].eq(0).all(), "Unstarted task has actual hours")
            projects = reference("projects").set_index("project_id")
            check((frame.created_date >= frame.project_id.map(projects.start_date)).all(), "Task created before project start")
            project_end = frame.project_id.map(projects.actual_end_date)
            finished_project = project_end.notna()
            check((frame.loc[finished_project, "created_date"] <= project_end[finished_project]).all(), "Task created after project ended")
            check((frame.loc[finished_project & frame.complete_date.notna(), "complete_date"] <= project_end[finished_project & frame.complete_date.notna()]).all(), "Task completed after project ended")
            check(frame.loc[finished_project, "task_status"].isin(["Complete", "Cancelled"]).all(), "Closed project contains open tasks")
            people = reference("employees").set_index("employee_id")
            leader_team = frame.project_id.map(projects.supervisor_id).map(people.team_id)
            check((frame.employee_id.map(people.team_id) == leader_team).all(), "Task assignee outside project supervisor's functional team")
        elif name == "employee_training":
            hired_before("employee_id", "assigned_date")
            for first, second in (("assigned_date", "start_date"), ("assigned_date", "due_date"), ("start_date", "completion_date"), ("completion_date", "certification_expiry")):
                ordered(first, second)
            check((frame.completion_status.eq("Completed") == frame.completion_date.notna()).all(), "Training completion date/status disagree")
            check(frame.loc[frame.completion_status == "Completed", "start_date"].notna().all(), "Completed training needs start_date")
            awarded = frame.certification_awarded
            check(frame.loc[awarded, "completion_status"].eq("Completed").all(), "Certification requires completed training")
            check(frame.loc[awarded, "certification_expiry"].notna().all(), "Certification requires expiry")
            check(frame.loc[~awarded, "certification_expiry"].isna().all(), "Expiry without certification")
            check((frame.loc[awarded, "assessment_score"] >= 70).all(), "Certification requires passing assessment")
        elif name == "employee_goals":
            ordered("start_date", "end_date")
            hired_before("employee_id", "start_date")
            check((frame.loc[frame.complete_status == "Completed", "end_date"] <= pd.Timestamp(config.cutoff)).all(), "Goal completed in the future")
        elif name == "performance_reviews":
            check(not frame.duplicated(["employee_id", "review_period"]).any(), "Duplicate employee review in period")
            employees = reference("employees").set_index("employee_id")
            check(frame.employee_id.ne(frame.reviewer_id).all(), "Self review is not a manager performance review")
            check((frame.reviewer_id == frame.employee_id.map(employees.supervisor_id)).all(), "Reviewer is not supervisor")
            tasks, goals = reference("project_tasks"), reference("employee_goals")
            for period, group in frame.groupby("review_period"):
                quarter = pd.Period(period.replace("-Q", "Q"), freq="Q")
                end = quarter.end_time.normalize()
                check(quarter.end_time.date() <= config.cutoff, f"Review {period} is an unfinished period")
                check((group.employee_id.map(employees.hire_date) <= end - pd.Timedelta(days=30)).all(), f"Review {period} before minimum tenure")
                check((group.reviewer_id.map(employees.hire_date) <= end).all(), f"Reviewer {period} not yet hired")
                task_metrics, goal_metrics = completion_metrics(tasks, goals, period, end.date())
                for column, metrics in (("task_completion_pct", task_metrics), ("goal_completion_pct", goal_metrics)):
                    expected = group.employee_id.map(metrics).astype(float)
                    actual = group[column].to_numpy(dtype=float, na_value=np.nan)
                    check(np.allclose(actual, expected, atol=0.005, equal_nan=True), f"{period}: {column} differs from source records")
            components = frame[["rating_work_quality", "rating_time_mgmt", "rating_comm", "rating_adapt"]]
            ratings = (components.mul(10).round().sum(axis=1) / 40).round(2)
            check(np.allclose(frame.rating_overall.astype(float), ratings.astype(float), atol=0.005, equal_nan=True), "Overall rating differs from component average")
        elif name == "feedback_survey_data":
            hired_before("subject_employee_id", "survey_date")
            hired_before("reviewer_id", "survey_date")
            check(frame.subject_employee_id.ne(frame.reviewer_id).all(), "Feedback reviewer cannot be subject")
            peers = frame.reviewer_relationship == "Peer"
            teams = reference("employees").set_index("employee_id").team_id
            check((frame.loc[peers, "subject_employee_id"].map(teams) == frame.loc[peers, "reviewer_id"].map(teams)).all(), "Peer reviewer outside subject team")
            expected_period = frame.survey_date.dt.to_period("Q").astype(str).str.replace("Q", "-Q")
            check((expected_period == frame.feedback_period).all(), "Feedback period differs from survey date")
        elif name == "q12_groups":
            check(frame.loc[frame.group_type == "Department", "department_id"].notna().all(), "Department group needs department_id")
            check(frame.loc[frame.group_type == "Team", "team_id"].notna().all(), "Team group needs team_id")
            check(frame.loc[frame.group_type == "Manager", "manager_id"].notna().all(), "Manager group needs manager_id")
            mask = frame.team_id.notna()
            teams = reference("teams").set_index("team_id")
            check((frame.loc[mask, "team_id"].map(teams.department_id) == frame.loc[mask, "department_id"]).all(), "Reporting group team and department disagree")
        elif name == "q12_surveys":
            ordered("start_date", "end_date")
            check((frame.respondent_count <= frame.eligible_employees).all(), "Respondents exceed eligible employees")
        elif name == "q12_results":
            counts = frame[[f"score_{score}_count" for score in range(1, 6)]]
            total = counts.sum(axis=1, min_count=5)
            disclosed = ~frame.is_suppressed
            check(frame.loc[disclosed, counts.columns].notna().all().all(), "Unsuppressed results require full distribution")
            check((total[disclosed] == frame.loc[disclosed, "response_count"]).all(), "Response counts differ from distribution")
            weighted = sum(frame[f"score_{score}_count"] * score for score in range(1, 6))
            expected_mean = weighted / total.replace(0, pd.NA)
            expected_top = frame.score_5_count * 100 / total.replace(0, pd.NA)
            for column, expected in (("mean_score", expected_mean), ("top_box_pct", expected_top)):
                check(np.allclose(frame.loc[disclosed, column].to_numpy(dtype=float, na_value=np.nan), expected[disclosed].to_numpy(dtype=float, na_value=np.nan), atol=0.005, equal_nan=True), f"{column} differs from score distribution")
            private_columns = list(counts.columns) + ["mean_score", "top_box_pct", "benchmark_pct", "response_count"]
            check(frame.loc[frame.is_suppressed, private_columns].isna().all().all(), "Suppressed results disclose values")
            check(frame.benchmark_pct.isna().all(), "External benchmarks require an authentic source and are not generated")
        elif name == "self_assessments":
            hired_before("employee_id", "submission_date")
            check(not frame.duplicated(["employee_id", "review_period"]).any(), "Duplicate self assessment in period")
            for period, group in frame.groupby("review_period"):
                end = pd.Period(period.replace("-Q", "Q"), freq="Q").end_time.normalize()
                check((group.submission_date >= end).all(), "Self assessment submitted before period end")
        elif name == "manager_notes":
            hired_before("employee_id", "recorded_date")
            hired_before("supervisor_id", "recorded_date")
            ordered("observed_date", "recorded_date")
        elif name == "email_records":
            hired_before("sender_id", "sent_at")
            replies = frame.reply_to_id.notna()
            original = frame.set_index("email_id")
            check((frame.loc[replies, "sent_at"] >= frame.loc[replies, "reply_to_id"].map(original.sent_at)).all(), "Reply precedes original email")
            check((frame.loc[replies, "thread_id"] == frame.loc[replies, "reply_to_id"].map(original.thread_id)).all(), "Reply changes thread")
        elif name == "email_recipients":
            emails = reference("email_records").set_index("email_id")
            employee_dates = reference("employees").set_index("employee_id").hire_date
            check((frame.email_id.map(emails.sent_at) >= frame.recipient_id.map(employee_dates)).all(), "Email recipient not yet hired")
        report["status"] = "failed" if errors else "generated"
    except Exception as error:
        errors.append(f"{type(error).__name__}: {error}")
    return report


def validate_database(config, names=None):
    return {name: validate_dataset(config, name) for name in (names if names is not None else SCHEMAS)}
