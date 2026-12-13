import re
import unicodedata
from datetime import date, timedelta

import numpy as np
from faker import Faker

from .config import LEVELS
from .utils import employee_traits, random_date, random_source, read_dataset, success_probability


def organization(config):
    rng = random_source(config.seed, "organization")
    fake = Faker("en_US")
    fake.seed_instance(config.seed)
    departments, teams, positions, employees = [], [], [], []
    director_ids = {index: index + 1 for index in range(1, len(config.departments) + 1)}
    next_employee = len(config.departments) + 2
    team_positions = {}
    for department_id, (name, _, team_names) in enumerate(config.departments, 1):
        departments.append(dict(department_id=department_id, department_name=name, department_head=director_ids[department_id]))
        for team_name in team_names:
            team_id = len(teams) + 1
            teams.append(dict(team_id=team_id, team_name=team_name, department_id=department_id, team_lead=next_employee))
            next_employee += 1
            for level in LEVELS[:4]:
                noun = "Engineer" if "Engineering" in team_name else "Analyst"
                if name == "Retail Banking":
                    noun = "Banking Associate"
                if team_name == "Legal Affairs":
                    noun = "Legal Specialist"
                title = f"{team_name} {noun}"
                if level == "Entry":
                    title = f"Junior {title}"
                elif level == "Senior":
                    title = f"Senior {title}"
                elif level == "Manager":
                    title = f"{team_name} Manager"
                position_id = len(positions) + 1
                team_positions[team_id, level] = position_id
                positions.append(dict(position_id=position_id, position_title=title, department_id=str(department_id), department_name=name, seniority_level=level))
    director_positions = {}
    for department in departments:
        position_id = len(positions) + 1
        director_positions[department["department_id"]] = position_id
        positions.append(dict(position_id=position_id, position_title=f"Director of {department['department_name']}", department_id=str(department["department_id"]), department_name=department["department_name"], seniority_level="Director"))
    executive_department = len(departments)
    ceo_position = len(positions) + 1
    positions.append(dict(position_id=ceo_position, position_title="Chief Executive Officer", department_id=str(executive_department), department_name=departments[-1]["department_name"], seniority_level="Executive"))

    def add_employee(employee_id, department_id, team_id, supervisor_id, level, position_id):
        if level == "Executive":
            hired = min(date(2000, 1, 3), config.simulation_start - timedelta(days=6000))
        elif level == "Director":
            hired = config.simulation_start - timedelta(days=int(rng.integers(4500, 5000)))
        elif level == "Manager":
            hired = config.simulation_start - timedelta(days=int(rng.integers(3650, 4000)))
        else:
            hired = random_date(rng, config.simulation_start - timedelta(days=3000), config.cutoff)
        role_start = hired
        window_start = max(hired + timedelta(days=540), config.simulation_start + timedelta(days=90))
        if level in ("Intermediate", "Senior") and window_start <= config.cutoff and rng.random() < config.promotion_probability:
            role_start = random_date(rng, window_start, config.cutoff)
        location = "1" if level in ("Director", "Executive") or rng.random() < 0.72 else "2"
        employees.append(dict(
            employee_id=employee_id,
            employee_fname=fake.first_name(),
            employee_lname=fake.last_name(),
            location_id=location,
            department_id=str(department_id),
            team_id=str(team_id),
            supervisor_id=supervisor_id,
            position_id=position_id,
            seniority_level=level,
            hire_date=hired,
            role_start_date=role_start,
            employment_status="Leave" if level not in ("Manager", "Director", "Executive") and rng.random() < 0.035 else "Active",
            work_arrangement=str(rng.choice(("Remote", "Hybrid", "On-site"), p=(0.14, 0.62, 0.24))),
        ))

    executive_team = teams[-1]["team_id"]
    add_employee(1, executive_department, executive_team, 1, "Executive", ceo_position)
    for department in departments:
        department_id = department["department_id"]
        first_team = next(team for team in teams if team["department_id"] == department_id)
        add_employee(director_ids[department_id], department_id, first_team["team_id"], 1, "Director", director_positions[department_id])
    for team in teams:
        add_employee(team["team_lead"], team["department_id"], team["team_id"], director_ids[team["department_id"]], "Manager", team_positions[team["team_id"], "Manager"])
    minimums = np.array([1 + len(names) + int(index == executive_department) for index, (_, _, names) in enumerate(config.departments, 1)])
    weights = np.array([weight for _, weight, _ in config.departments], dtype=float)
    targets = weights / weights.sum() * config.company_size
    counts = np.maximum(minimums, np.floor(targets).astype(int))
    while counts.sum() < config.company_size:
        counts[np.argmax(targets - counts)] += 1
    while counts.sum() > config.company_size:
        eligible = np.where(counts > minimums, counts - targets, -np.inf)
        counts[np.argmax(eligible)] -= 1
    for department_id, count in enumerate(counts, 1):
        department_teams = [team for team in teams if team["department_id"] == department_id]
        remaining = int(count - minimums[department_id - 1])
        sizes = rng.multinomial(remaining, rng.dirichlet(np.full(len(department_teams), config.team_size_concentration)))
        for team, size in zip(department_teams, sizes):
            supervisors = [team["team_lead"]]
            if size > 35:
                add_employee(next_employee, department_id, team["team_id"], director_ids[department_id], "Manager", team_positions[team["team_id"], "Manager"])
                supervisors.append(next_employee)
                next_employee += 1
                size -= 1
            for _ in range(int(size)):
                level = str(rng.choice(LEVELS[:3], p=(0.27, 0.50, 0.23)))
                supervisor_id = int(rng.choice(supervisors))
                add_employee(next_employee, department_id, team["team_id"], supervisor_id, level, team_positions[team["team_id"], level])
                next_employee += 1
    employees.sort(key=lambda employee: employee["employee_id"])
    locations = [
        dict(location_id=1, location_name="Philadelphia Headquarters", city="Philadelphia", state="PA", postal_code="19103", location_type="HQ"),
        dict(location_id=2, location_name="Washington Regional Office", city="Washington", state="DC", postal_code="20005", location_type="Regional Office"),
    ]
    return dict(departments=departments, locations=locations, teams=teams, positions=positions, employees=employees)


def employee_history(config):
    employees = read_dataset(config, "employees")
    rows = []
    for employee in employees.itertuples(index=False):
        hired, role = employee.hire_date.date(), employee.role_start_date.date()
        retained_start = max(hired, config.simulation_start)
        if role > retained_start:
            rows.append(dict(
                entry_id=len(rows) + 1,
                employee_id=employee.employee_id,
                position_id=employee.position_id - 1,
                department_id=int(employee.department_id),
                location_id=employee.location_id,
                start_date=retained_start,
                end_date=role - timedelta(days=1),
                is_current=False,
                change_reason="Hire" if hired >= config.simulation_start else "Snapshot",
            ))
        rows.append(dict(
            entry_id=len(rows) + 1,
            employee_id=employee.employee_id,
            position_id=employee.position_id,
            department_id=int(employee.department_id),
            location_id=employee.location_id,
            start_date=max(role, config.simulation_start),
            is_current=True,
            change_reason="Promotion" if role > retained_start else ("Hire" if hired >= config.simulation_start else "Snapshot"),
        ))
    return rows


def email_accounts(config):
    employees = read_dataset(config, "employees", ["employee_id", "employee_fname", "employee_lname"])
    rows = []
    for employee in employees.itertuples(index=False):
        name = unicodedata.normalize("NFKD", f"{employee.employee_fname}.{employee.employee_lname}").encode("ascii", "ignore").decode().lower()
        local = re.sub(r"[^a-z.]", "", name)
        rows.append(dict(employee_id=employee.employee_id, email_address=f"{local}.{employee.employee_id}@veridian.example"))
    return rows


def employee_training(config):
    employees = read_dataset(config, "employees")
    teams = read_dataset(config, "teams").set_index("team_id")
    traits = employee_traits(config, employees)
    rng = random_source(config.seed, "employee_training")
    rows = []
    for employee in employees.itertuples(index=False):
        first_day = max(config.simulation_start, employee.hire_date.date())
        for year in range(first_day.year, config.cutoff.year + 1):
            start, end = max(first_day, date(year, 1, 1)), min(config.cutoff, date(year, 12, 31))
            if end < start:
                continue
            for enrollment in range(config.training_per_employee_year):
                assigned = random_date(rng, start, end)
                due = assigned + timedelta(days=45)
                began = assigned + timedelta(days=int(rng.integers(0, 18)))
                mandatory = enrollment == 0
                leadership = employee.seniority_level in ("Manager", "Director", "Executive")
                category = "Compliance" if mandatory else ("Leadership" if leadership else "Technical")
                program = "Annual Information Security and AML" if mandatory else ("People Management" if leadership else f"{teams.loc[int(employee.team_id), 'team_name']} Professional Practice")
                estimated = 3.0 if mandatory else float(rng.choice((4, 8, 16, 24)))
                finish = began + timedelta(days=int(rng.integers(1, 24)))
                probability = success_probability(*traits[int(employee.employee_id)])
                completed = finish <= config.cutoff and rng.random() < probability
                status = "Completed" if completed else ("Not started" if began > config.cutoff else ("Expired" if due < config.cutoff else "In progress"))
                score = round(float(np.clip(rng.normal(83 + traits[int(employee.employee_id)][0] * 5, 9), 0, 100)), 1) if completed else None
                certification = bool(completed and not mandatory and score >= 70 and rng.random() < 0.22)
                rows.append(dict(
                    training_id=len(rows) + 1,
                    employee_id=employee.employee_id,
                    program_name=program,
                    program_category=category,
                    training_type="Online course" if mandatory else ("Certification" if certification else "Workshop"),
                    provider="Veridian Learning & Development",
                    is_mandatory=mandatory,
                    assigned_date=assigned,
                    start_date=began if began <= config.cutoff else None,
                    due_date=due,
                    completion_date=finish if completed else None,
                    completion_status=status,
                    estimated_hours=estimated,
                    actual_hours=round(estimated * float(rng.uniform(0.8, 1.3)), 1) if completed else (0.0 if status == "Not started" else round(estimated * float(rng.uniform(0.05, 0.6)), 1)),
                    assessment_score=score,
                    certification_awarded=certification,
                    certification_expiry=finish + timedelta(days=365) if certification else None,
                ))
    return rows
