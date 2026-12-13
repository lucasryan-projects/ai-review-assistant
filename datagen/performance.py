from datetime import timedelta

import numpy as np
import pandas as pd

from .utils import completion_metrics, employee_traits, quarters, random_date, random_source, read_dataset, success_probability


def employee_goals(config):
    rng = random_source(config.seed, "employee_goals")
    employees = read_dataset(config, "employees")
    teams = read_dataset(config, "teams").set_index("team_id")
    traits = employee_traits(config, employees)
    rows = []
    for period, start, end in quarters(config):
        eligible = employees[employees.hire_date <= pd.Timestamp(end)]
        for employee in eligible.itertuples(index=False):
            for _ in range(config.goals_per_employee_quarter):
                began = max(start, employee.hire_date.date())
                probability = success_probability(*traits[int(employee.employee_id)])
                finished_period = pd.Period(period.replace("-Q", "Q"), freq="Q").end_time.date() <= config.cutoff
                status = ("Completed" if rng.random() < probability else str(rng.choice(("In Progress", "Cancelled"), p=(0.85, 0.15)))) if finished_period else "In Progress"
                action = str(rng.choice(("Improve exception handling", "Complete professional development", "Strengthen control documentation", "Improve service turnaround")))
                label = f"{action}: {teams.loc[int(employee.team_id), 'team_name']} ({period})"
                rows.append(dict(
                    goal_id=len(rows) + 1,
                    employee_id=employee.employee_id,
                    goal_description=label,
                    start_date=began,
                    end_date=end if finished_period else pd.Period(period.replace("-Q", "Q"), freq="Q").end_time.date(),
                    complete_status=status,
                ))
    return rows


def performance_reviews(config):
    rng = random_source(config.seed, "performance_reviews")
    employees = read_dataset(config, "employees")
    tasks = read_dataset(config, "project_tasks", ["employee_id", "created_date", "due_date", "complete_date", "task_status"])
    goals = read_dataset(config, "employee_goals", ["employee_id", "start_date", "end_date", "complete_status"])
    traits = employee_traits(config, employees)
    rows = []
    for period, _, end in quarters(config, completed=True):
        task_metrics, goal_metrics = completion_metrics(tasks, goals, period, end)
        eligible = employees[(employees.hire_date <= pd.Timestamp(end - timedelta(days=30))) & (employees.employee_id != employees.supervisor_id)]
        for employee in eligible.itertuples(index=False):
            ability, pressure = traits[int(employee.employee_id)]
            task_pct, goal_pct = task_metrics.get(employee.employee_id), goal_metrics.get(employee.employee_id)
            evidence = (task_pct - 75) / 100 if task_pct is not None else 0
            center = 3.45 + 0.32 * ability - 0.24 * pressure + 0.30 * evidence
            ratings = np.round(np.clip(rng.normal(center, (0.48, 0.55, 0.60, 0.55)), 1, 5), 1)
            overall = float(np.round(float(np.rint(ratings * 10).sum()) / 40, 2))
            rows.append(dict(
                review_id=len(rows) + 1,
                employee_id=employee.employee_id,
                reviewer_id=employee.supervisor_id,
                review_period=period,
                task_completion_pct=task_pct,
                goal_completion_pct=goal_pct,
                rating_work_quality=ratings[0],
                rating_time_mgmt=ratings[1],
                rating_comm=ratings[2],
                rating_adapt=ratings[3],
                rating_overall=overall,
            ))
    return rows


def feedback_survey_data(config):
    rng = random_source(config.seed, "feedback_survey_data")
    employees = read_dataset(config, "employees")
    traits = employee_traits(config, employees)
    team_members = {team: group for team, group in employees.groupby("team_id")}
    rows = []
    for employee in employees.itertuples(index=False):
        peers = team_members[employee.team_id]
        peers = peers[peers.employee_id != employee.employee_id]
        for _ in range(config.feedback_per_employee):
            if peers.empty:
                continue
            reviewer = peers.iloc[int(rng.integers(len(peers)))]
            start = max(config.simulation_start, employee.hire_date.date(), reviewer.hire_date.date())
            submitted = random_date(rng, start, config.cutoff)
            ability, pressure = traits[int(employee.employee_id)]
            rating = round(float(np.clip(rng.normal(3.6 + 0.3 * ability - 0.15 * pressure, 0.7), 1, 5)), 1)
            period = str(pd.Period(submitted, freq="Q")).replace("Q", "-Q")
            rows.append(dict(
                survey_id=len(rows) + 1,
                subject_employee_id=employee.employee_id,
                reviewer_id=int(reviewer.employee_id),
                reviewer_relationship="Peer",
                survey_date=submitted,
                competency=str(rng.choice(("Communication", "Teamwork", "Reliability", "Problem solving"))),
                rating=rating,
                feedback_period=period,
                visibility_level=str(rng.choice(("Manager", "HR", "Employee"), p=(0.55, 0.10, 0.35))),
            ))
    return rows
