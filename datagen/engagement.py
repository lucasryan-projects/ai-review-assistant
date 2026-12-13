import pandas as pd

from .utils import quarters, read_dataset


def q12_groups(config):
    rows = [dict(group_id=1, group_name="Veridian Financial Group", group_type="Company")]
    for department in read_dataset(config, "departments").itertuples(index=False):
        rows.append(dict(group_id=len(rows) + 1, group_name=department.department_name, group_type="Department", department_id=department.department_id))
    for team in read_dataset(config, "teams").itertuples(index=False):
        rows.append(dict(group_id=len(rows) + 1, group_name=team.team_name, group_type="Team", department_id=team.department_id, team_id=team.team_id))
    return rows


def self_assessments(config):
    employees = read_dataset(config, "employees", ["employee_id", "hire_date"])
    rows = []
    for period, _, end in quarters(config, completed=True):
        eligible = employees[employees.hire_date <= pd.Timestamp(end)]
        for employee in eligible.itertuples(index=False):
            rows.append(dict(assessment_id=len(rows) + 1, employee_id=employee.employee_id, review_period=period, submission_date=end))
    return rows
