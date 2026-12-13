import hashlib
from datetime import timedelta

import numpy as np
import pandas as pd

from .schema import SCHEMAS


def random_source(seed, namespace):
    digest = hashlib.sha256(f"{seed}:{namespace}".encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "big"))


def random_date(rng, start, end):
    if end < start:
        raise ValueError(f"Invalid date interval: {start} to {end}")
    return start + timedelta(days=int(rng.integers(0, (end - start).days + 1)))


def quarters(config, completed=False):
    for period in pd.period_range(config.simulation_start, config.cutoff, freq="Q"):
        start = max(period.start_time.date(), config.simulation_start)
        end = period.end_time.date()
        if not completed or end <= config.cutoff:
            yield str(period).replace("Q", "-Q"), start, min(end, config.cutoff)


def read_dataset(config, name, columns=None):
    schema = SCHEMAS[name]
    path = config.output_dir / schema.path
    if not schema.columns:
        if path.stat().st_size:
            raise ValueError(f"{name}: expected an empty file without a schema")
        return pd.DataFrame()
    header = pd.read_csv(path, nrows=0)
    if list(header.columns) != schema.columns:
        raise ValueError(f"{name}: column names/order do not match specification")
    frame = pd.read_csv(path, usecols=columns, dtype="string", keep_default_na=False)
    frame = frame.replace("", pd.NA)
    for column, kind in schema.types.items():
        if columns is not None and column not in columns:
            continue
        if kind in ("int", "float"):
            frame[column] = pd.to_numeric(frame[column], errors="raise").astype("Int64" if kind == "int" else "Float64")
        elif kind == "bool":
            values = frame[column].dropna()
            if not values.isin(["True", "False"]).all():
                raise ValueError(f"{name}.{column}: expected True or False")
            frame[column] = frame[column].map({"True": True, "False": False}).astype("boolean")
        elif kind == "date":
            frame[column] = pd.to_datetime(frame[column], errors="raise")
    return frame if columns is None else frame[columns]


def write_dataset(config, name, rows):
    schema = SCHEMAS[name]
    path = config.output_dir / schema.path
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(rows, pd.DataFrame):
        frame = rows
    else:
        unexpected = set().union(*(row.keys() for row in rows)) - set(schema.columns) if rows else set()
        if unexpected:
            raise ValueError(f"{name}: unknown generated columns: {sorted(unexpected)}")
        frame = pd.DataFrame(rows, columns=schema.columns)
    if set(frame.columns) - set(schema.columns):
        raise ValueError(f"{name}: generated columns do not match specification")
    if list(frame.columns) != schema.columns:
        frame = frame.reindex(columns=schema.columns)
    temporary = path.with_suffix(".csv.tmp")
    if path.exists() and not config.overwrite:
        raise FileExistsError(f"Refusing to overwrite {path}; pass --overwrite explicitly")
    if schema.columns:
        for column, kind in schema.types.items():
            if kind == "int":
                frame[column] = pd.array(frame[column], dtype="Int64")
        frame.to_csv(temporary, index=False, date_format="%Y-%m-%d", lineterminator="\n")
    else:
        temporary.write_bytes(b"")
    temporary.replace(path)


def employee_traits(config, employees):
    result = {}
    team_pressure = {}
    for employee in employees.itertuples(index=False):
        team = str(employee.team_id)
        if team not in team_pressure:
            team_pressure[team] = random_source(config.seed, f"team:{team}").normal(0, 0.45)
        rng = random_source(config.seed, f"employee:{employee.employee_id}")
        ability = rng.normal(0, 0.7)
        pressure = team_pressure[team] + rng.normal(0, 0.25)
        result[int(employee.employee_id)] = (ability, pressure)
    return result


def success_probability(ability, pressure):
    return float(np.clip(0.78 + 0.10 * ability - 0.12 * pressure, 0.35, 0.97))


def completion_metrics(tasks, goals, period, end):
    task_dates = tasks["due_date"].fillna(tasks["created_date"])
    goal_dates = goals["end_date"].fillna(goals["start_date"])
    task_mask = task_dates.dt.to_period("Q").astype(str) == period.replace("-Q", "Q")
    goal_mask = goal_dates.dt.to_period("Q").astype(str) == period.replace("-Q", "Q")
    task_rows = tasks.loc[task_mask].copy()
    task_rows["done"] = (task_rows["task_status"] == "Complete") & (task_rows["complete_date"] <= pd.Timestamp(end))
    goal_rows = goals.loc[goal_mask].copy()
    goal_rows["done"] = goal_rows["complete_status"] == "Completed"
    return (
        (task_rows.groupby("employee_id")["done"].mean() * 100).round(2).to_dict(),
        (goal_rows.groupby("employee_id")["done"].mean() * 100).round(2).to_dict(),
    )
