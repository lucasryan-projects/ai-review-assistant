from datetime import timedelta

import numpy as np

from .utils import employee_traits, random_date, random_source, read_dataset, success_probability


def projects(config):
    rng = random_source(config.seed, "projects")
    employees = read_dataset(config, "employees")
    teams = read_dataset(config, "teams")
    supervisors = employees[employees.seniority_level.isin(["Manager", "Senior"])]
    rows = []
    for project_id in range(1, config.project_count + 1):
        leader = supervisors.iloc[int(rng.integers(len(supervisors)))]
        team = teams[teams.team_id == int(leader.team_id)].iloc[0]
        start = random_date(rng, max(config.simulation_start, leader.role_start_date.date()), config.cutoff)
        target = start + timedelta(days=int(rng.integers(45, 240)))
        actual = target + timedelta(days=int(rng.normal(8, 22)))
        actual = max(start + timedelta(days=14), actual)
        finished = actual <= config.cutoff and rng.random() < 0.9
        status = "Complete" if finished else str(rng.choice(("Active", "Suspended", "Cancelled"), p=(0.83, 0.10, 0.07)))
        initiative = str(rng.choice(("Process Improvement", "Controls Review", "Service Modernization", "Quarterly Delivery", "Quality Assurance")))
        rows.append(dict(
            project_id=project_id,
            supervisor_id=int(leader.employee_id),
            project_name=f"{team.team_name}: {initiative} {project_id:03d}",
            type=team.team_name,
            start_date=start,
            target_end_date=target,
            actual_end_date=actual if finished else None,
            status=status,
        ))
    return rows


def project_tasks(config):
    rng = random_source(config.seed, "project_tasks")
    employees = read_dataset(config, "employees")
    projects_frame = read_dataset(config, "projects")
    employee_index = employees.set_index("employee_id")
    traits = employee_traits(config, employees)
    rows = []
    for project in projects_frame.itertuples(index=False):
        leader = employee_index.loc[project.supervisor_id]
        end = project.actual_end_date.date() if project.status == "Complete" else config.cutoff
        eligible = employees[(employees.team_id == leader.team_id) & (employees.hire_date <= project.start_date) & (~employees.seniority_level.isin(["Director", "Executive"]))]
        if eligible.empty:
            raise ValueError(f"Project {project.project_id} has no eligible team members")
        participants = eligible.sample(n=min(len(eligible), int(rng.integers(5, 13))), random_state=int(rng.integers(0, 2**31)))
        task_count = int(rng.poisson(config.tasks_per_project))
        for _ in range(task_count):
            complexity_index = int(rng.choice(3, p=(0.30, 0.49, 0.21)))
            weights = np.where(participants.seniority_level.isin(["Senior", "Manager"]), 2.8 if complexity_index == 2 else 0.7, 1.0)
            employee = participants.iloc[int(rng.choice(len(participants), p=weights / weights.sum()))]
            ability, pressure = traits[int(employee.employee_id)]
            created = random_date(rng, project.start_date.date(), end)
            estimated = round(float(rng.lognormal(np.log((6, 18, 42)[complexity_index]), 0.35)), 1)
            due = created + timedelta(days=max(2, int(estimated / 3 + rng.integers(3, 12))))
            if project.status == "Complete":
                due = min(due, end)
            began = min(created + timedelta(days=int(rng.integers(0, 5))), end)
            finish = began + timedelta(days=max(1, int(estimated / 4 * np.exp(0.2 * pressure - 0.1 * ability) + rng.integers(1, 10))))
            completed = finish <= end and rng.random() < success_probability(ability, pressure)
            if project.status == "Complete":
                status = "Complete" if completed else "Cancelled"
            elif project.status == "Cancelled":
                status = "Complete" if completed else "Cancelled"
            elif completed:
                status = "Complete"
            elif began >= config.cutoff:
                status = "Not Started"
            else:
                status = str(rng.choice(("In Progress", "Suspended", "Not Started"), p=(0.75, 0.08, 0.17)))
            actual_hours = estimated * float(np.clip(rng.normal(1.05 + 0.18 * pressure - 0.08 * ability, 0.24), 0.4, 2.2))
            if status != "Complete":
                actual_hours *= float(rng.uniform(0.05, 0.75))
            if status == "Not Started":
                actual_hours = 0.0
            title = str(rng.choice(("Validate controls", "Reconcile exceptions", "Review requirements", "Prepare release", "Analyze findings", "Test workflow")))
            rows.append(dict(
                task_id=len(rows) + 1,
                project_id=project.project_id,
                employee_id=int(employee.employee_id),
                title=f"{title}: {project.type}",
                priority=str(rng.choice(("Low", "Medium", "High", "Critical"), p=(0.13, 0.51, 0.30, 0.06))),
                complexity=("Low", "Medium", "High")[complexity_index],
                created_date=created,
                start_date=began if status != "Not Started" else None,
                due_date=due,
                complete_date=finish if status == "Complete" else None,
                task_status=status,
                estimated_hours=estimated,
                actual_hours=round(actual_hours, 1),
                revision_count=int(rng.poisson(max(0.05, 0.25 + 0.3 * complexity_index - 0.1 * ability))) if status == "Complete" else 0,
            ))
    return rows
