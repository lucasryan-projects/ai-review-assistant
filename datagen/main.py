import argparse
import importlib.metadata
import json
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "datagen"

from . import engagement, operational, organizational, performance
from .config import Config
from .schema import DEPENDENCIES, ORGANIZATION, SCHEMAS
from .utils import write_dataset
from .validation import validate_database, validate_dataset


GENERATORS = {
    "employee_history": organizational.employee_history,
    "email_accounts": organizational.email_accounts,
    "employee_training": organizational.employee_training,
    "projects": operational.projects,
    "project_tasks": operational.project_tasks,
    "employee_goals": performance.employee_goals,
    "performance_reviews": performance.performance_reviews,
    "feedback_survey_data": performance.feedback_survey_data,
    "q12_groups": engagement.q12_groups,
    "self_assessments": engagement.self_assessments,
}


def generation_plan(config, selected=None):
    requested = set(SCHEMAS if selected is None else selected)
    unknown = requested - SCHEMAS.keys()
    if unknown:
        raise ValueError(f"Unknown datasets: {', '.join(sorted(unknown))}")
    replace = set(requested) if config.overwrite else set()
    if requested.intersection(ORGANIZATION):
        requested.update(ORGANIZATION)
        if config.overwrite:
            replace.update(ORGANIZATION)
    changed = True
    while changed:
        previous = (set(requested), set(replace))
        if config.overwrite:
            for name, schema in SCHEMAS.items():
                dependencies = set(DEPENDENCIES.get(name, ())) | {target for target, _ in schema.foreign.values()}
                if set(dependencies).intersection(replace) and (config.output_dir / SCHEMAS[name].path).exists():
                    requested.add(name)
                    replace.add(name)
        for name in tuple(requested):
            requested.update(DEPENDENCIES.get(name, ()))
            requested.update(target for target, _ in SCHEMAS[name].foreign.values())
        if requested.intersection(ORGANIZATION):
            requested.update(ORGANIZATION)
        changed = previous != (requested, replace)
    return [name for name in SCHEMAS if name in requested], replace


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, indent=2, default=str, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def generate(config, selected=None):
    config.validate()
    previous_path = config.output_dir / "generation_summary.json"
    if previous_path.exists():
        previous = json.loads(previous_path.read_text(encoding="utf-8"))["config"]
        current = json.loads(json.dumps(asdict(config), default=str))
        defaults = json.loads(json.dumps(asdict(Config()), default=str))
        differences = [key for key in current if key not in ("output_dir", "overwrite") and current[key] != previous.get(key, defaults[key])]
        if differences and (selected is not None or not config.overwrite):
            raise ValueError(f"Configuration changed ({', '.join(differences)}). Run full generation with --overwrite or choose a new output directory.")
    plan, replace = generation_plan(config, selected)
    reports = {}
    if set(plan).intersection(ORGANIZATION):
        existing = [name for name in ORGANIZATION if (config.output_dir / SCHEMAS[name].path).exists()]
        if existing and len(existing) != len(ORGANIZATION) and not set(ORGANIZATION).issubset(replace):
            raise ValueError("Partial organizational layer exists. Use --datasets employees --overwrite to regenerate it consistently.")
        if not existing or set(ORGANIZATION).issubset(replace):
            try:
                layer = organizational.organization(config)
                for name in ORGANIZATION:
                    write_dataset(config, name, layer[name])
                del layer
            except Exception as error:
                for name in ORGANIZATION:
                    reports[name] = dict(status="failed", row_count=0, failed_checks=[f"Organizational generation failed: {type(error).__name__}: {error}"])
                return finish(config, reports, plan)
        for name in ORGANIZATION:
            reports[name] = validate_dataset(config, name)
            reports[name]["action"] = "written" if not existing or name in replace else "reused"
        if any(reports[name]["status"] == "failed" for name in ORGANIZATION):
            return finish(config, reports, plan)
    for name in plan:
        if name in ORGANIZATION:
            continue
        schema = SCHEMAS[name]
        path = config.output_dir / schema.path
        dependencies = DEPENDENCIES.get(name, ())
        failures = [dependency for dependency in dependencies if reports.get(dependency, {}).get("status") == "failed"]
        if failures and not schema.reason:
            reports[name] = dict(status="failed", row_count=0, failed_checks=[f"Blocked by failed dependencies: {', '.join(failures)}"])
            continue
        action = "reused" if path.exists() and name not in replace else "written"
        try:
            if action == "written":
                rows = [] if schema.reason else GENERATORS[name](config)
                write_dataset(config, name, rows)
                del rows
            reports[name] = validate_dataset(config, name)
            reports[name]["action"] = action
        except Exception as error:
            reports[name] = dict(status="failed", row_count=0, action=action, failed_checks=[f"{type(error).__name__}: {error}"])
    return finish(config, reports, plan)


def finish(config, reports, plan):
    for name in plan:
        if name not in reports:
            reports[name] = dict(status="failed", row_count=0, failed_checks=["Generation stopped after organizational validation failed"])
    versions = {package: importlib.metadata.version(package) for package in ("numpy", "pandas", "Faker")}
    summary = dict(config=asdict(config), versions=versions, datasets=reports)
    summary["valid"] = all(report["status"] != "failed" for report in reports.values())
    write_report(config.output_dir / "generation_summary.json", summary)
    write_report(config.output_dir / "validation_report.json", summary)
    return summary


def parser():
    result = argparse.ArgumentParser(description="Generate and validate Veridian Financial Group CSV datasets.")
    result.add_argument("--datasets", nargs="+", choices=tuple(SCHEMAS), help="Dataset names; dependencies are included automatically")
    result.add_argument("--validate-only", action="store_true", help="Validate CSVs without modifying datasets")
    result.add_argument("--output-dir", type=Path, default=Config().output_dir)
    result.add_argument("--overwrite", action="store_true", help="Replace requested datasets and existing affected dependents")
    result.add_argument("--seed", type=int)
    result.add_argument("--company-size", type=int)
    result.add_argument("--simulation-start", type=date.fromisoformat)
    result.add_argument("--simulation-end", type=date.fromisoformat)
    result.add_argument("--reference-date", type=date.fromisoformat)
    result.add_argument("--project-count", type=int)
    result.add_argument("--tasks-per-project", type=int)
    return result


def main(argv=None):
    arguments = parser().parse_args(argv)
    config = Config(output_dir=arguments.output_dir.resolve(), overwrite=arguments.overwrite)
    summary_path = config.output_dir / "generation_summary.json"
    if summary_path.exists() and (arguments.validate_only or not arguments.overwrite):
        previous = json.loads(summary_path.read_text(encoding="utf-8"))["config"]
        for key, value in previous.items():
            if key not in ("output_dir", "overwrite"):
                setattr(config, key, date.fromisoformat(value) if key in ("simulation_start", "simulation_end", "reference_date") else value)
    for key in ("seed", "company_size", "simulation_start", "simulation_end", "reference_date", "project_count", "tasks_per_project"):
        value = getattr(arguments, key)
        if value is not None:
            setattr(config, key, value)
    try:
        config.validate()
        if arguments.validate_only:
            names = generation_plan(config, arguments.datasets)[0] if arguments.datasets else list(SCHEMAS)
            reports = validate_database(config, names)
            summary = dict(config=asdict(config), datasets=reports, valid=all(report["status"] != "failed" for report in reports.values()))
            write_report(config.output_dir / "validation_report.json", summary)
        else:
            summary = generate(config, arguments.datasets)
        for name, report in summary["datasets"].items():
            print(f"{name:25} {report['status']:17} {report['row_count']:>8,}")
            for failure in report["failed_checks"]:
                print(f"  ERROR: {failure}")
        print(f"Report: {config.output_dir / 'validation_report.json'}")
        return 0 if summary["valid"] else 1
    except (ValueError, FileExistsError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
